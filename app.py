import streamlit as st
import pandas as pd
import numpy as np
import requests
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import time

st.set_page_config(page_title='RSI135猎手 V3.5 山河迁徙',layout='wide')
DEFAULT='''
000425 徐工机械
002493 荣盛石化
002594 比亚迪
002459 晶澳科技
000783 长江证券
000977 浪潮信息
002129 TCL中环
000338 潍柴动力
002460 赣锋锂业
000983 山西焦煤
000725 京东方Ａ
002371 北方华创
002600 领益智造
000157 中联重科
002304 洋河股份
000063 中兴通讯
002236 大华股份
000938 紫光股份
000768 中航西飞
000066 中国长城
000776 广发证券
000166 申万宏源
002415 海康威视
000625 长安汽车
002230 科大讯飞
000100 TCL科技
002142 宁波银行
000661 长春高新
002050 三花智控
002601 龙佰集团
600031 三一重工
002252 上海莱士
002241 歌尔股份
002475 立讯精密
002179 中航光电
000651 格力电器
002352 顺丰控股
000858 五 粮 液
001979 招商蛇口
000333 美的集团
002311 海大集团
002027 分众传媒
000538 云南白药
000596 古井贡酒
000001 平安银行
002271 东方雨虹
600000 浦发银行
000002 万  科Ａ
000400 许继电气
000895 双汇发展
'''
COLORS={'幽谷寻踪':'#227a65','山谷回春':'#75b98a','中位观察':'#999999','顺势登山':'#d8a044','山顶警戒':'#e87955','悬崖预警':'#b73545','弱势下探':'#7765aa'}
@st.cache_data(ttl=900,show_spinner=False)
def fetch(code):
    symbol=('sh' if code.startswith('6') else 'sz')+code
    errors=[]
    for host in ['https://web.ifzq.gtimg.cn','https://web.sqt.gtimg.cn']:
        for attempt in range(2):
            try:
                r=requests.get(host+'/appstock/app/fqkline/get',params={'param':f'{symbol},day,,,900,qfq'},timeout=10,headers={'User-Agent':'Mozilla/5.0'})
                r.raise_for_status(); obj=r.json()['data'][symbol]; rows=obj.get('qfqday') or obj.get('day')
                if not rows: raise ValueError('无日线')
                d=pd.DataFrame([x[:6] for x in rows],columns=['日期','开盘','收盘','最高','最低','成交量']); d['日期']=pd.to_datetime(d['日期']); d.iloc[:,1:]=d.iloc[:,1:].apply(pd.to_numeric,errors='coerce'); d=d.dropna().drop_duplicates('日期').sort_values('日期').reset_index(drop=True)
                for c in d.columns[1:]:d[c]=d[c].astype(float)
                if len(d)<400: raise ValueError('历史不足400根')
                return d,host+(' 前复权' if obj.get('qfqday') else ' 未复权')
            except Exception as e:errors.append(str(e));time.sleep(.3)
    raise ValueError('; '.join(errors))

def rsi(s,n):
    delta=s.diff(); g=delta.clip(lower=0); l=-delta.clip(upper=0)
    # Wilder initialization: first n changes use arithmetic mean.
    for x in (g,l):
        x.iloc[n]=x.iloc[1:n+1].mean(); x.iloc[:n]=np.nan
    a=g.ewm(alpha=1/n,adjust=False).mean(); b=l.ewm(alpha=1/n,adjust=False).mean()
    return (100-100/(1+a/b)).mask((a==0)&(b==0),50)

def analyze(d,window=504):
    d=d.copy(); s=d['收盘']
    for n in (12,27,135):d[f'RSI{n}']=rsi(s,n)
    for n,label in [(135,'长线百分位'),(27,'中线百分位')]:
        d[label]=d[f'RSI{n}'].rolling(window,min_periods=252).apply(lambda x:100*np.mean(x<=x[-1]),raw=True)
    a,b,c=d.RSI12,d.RSI27,d.RSI135; p,q=d['长线百分位'],d['中线百分位']; ma=s.rolling(20).mean(); up=(a>a.shift(3))&(b>b.shift(3)); down=(a<a.shift(3))&(b<b.shift(3)); low=(p<=20)|(q<=15); high=(p>=80)|(q>=85)
    d['区域']=np.select([high&down,high,low&up,low&down,low,(a>b)&(b>=50)&(s>ma)],['悬崖预警','山顶警戒','山谷回春','弱势下探','幽谷寻踪','顺势登山'],default='中位观察'); d.loc[p.isna()|q.isna(),'区域']=None
    d['持续天数']=d.groupby(d['区域'].ne(d['区域'].shift()).cumsum()).cumcount()+1
    d['回春评分']=(25*low.astype(int)+25*(a>a.shift(3)).astype(int)+20*(b>b.shift(3)).astype(int)+15*(a>b).astype(int)+15*(s>ma).astype(int)).where(low,0)
    d['山顶风险']=(30*high.astype(int)+25*(a<a.shift(3)).astype(int)+20*(b<b.shift(3)).astype(int)+15*(a<b).astype(int)+10*(s<ma).astype(int)).where(high,0)
    return d

def scan(item,window):
    code,name=item
    try:
        d,source=fetch(code); d=analyze(d,window); x=d.iloc[-1]; row={'代码':code,'名称':name,'价格':x['收盘'],'区域':x['区域'],'持续天数':x['持续天数'],'RSI短':x.RSI12,'RSI中':x.RSI27,'RSI长':x.RSI135,'长线百分位':x['长线百分位'],'中线百分位':x['中线百分位'],'回春评分':x['回春评分'],'山顶风险':x['山顶风险'],'日期':x['日期'].strftime('%Y-%m-%d'),'历史根数':len(d),'数据源':source}
        for n in (1,5,10,20):row[f'{n}日前区域']=d['区域'].iloc[-1-n]
        return row,d,None
    except Exception as e:return None,None,f'{code} {name}: {e}'

def backtest(d):
    # Signal at close, entry next open, exit after h sessions at close.
    rows=[]; change=d['区域'].notna()&d['区域'].ne(d['区域'].shift())&d['区域'].shift().notna()
    for i in np.flatnonzero(change.to_numpy()):
        for h in (5,10,20,30):
            if i+h>=len(d):continue
            entry=d['开盘'].iloc[i+1]; end=d['收盘'].iloc[i+h]; path=d['收盘'].iloc[i+1:i+h+1].to_numpy(); peak=np.maximum.accumulate(np.r_[entry,path])[1:]
            rows.append({'区域':d['区域'].iloc[i],'周期':h,'收益%':100*(end/entry-1),'最大回撤%':100*np.min(path/peak-1),'胜':int(end>entry)})
    return rows

st.title('RSI135猎手 V3.5 · 山河迁徙')
st.caption('山谷寻机 · 半山观察 · 山顶戒贪 · 区域研究，不是自动买卖指令')
with st.sidebar:
    raw=st.text_area('股票池：每行代码及名称',DEFAULT.strip(),height=240)
    window=st.selectbox('历史百分位窗口（交易日）',[504,252,756]); workers=st.slider('并发数',1,6,3)
    expected=st.date_input('预期最新行情日期（请按交易日修改）',value=pd.Timestamp.now(tz='Asia/Shanghai').date())
    start=st.button('开始扫描',type='primary'); retry=st.button('重试失败股票')
items=[]
for line in raw.splitlines():
    parts=line.strip().replace(',',' ').split(maxsplit=1)
    if parts and len(parts[0])==6 and parts[0].isdigit() and parts[0].startswith(('00','30','60')):items.append((parts[0],parts[1] if len(parts)>1 else parts[0]))
items=list(dict(items).items())[:50]
if start or retry:
    if start or 'results' not in st.session_state:st.session_state.results={};st.session_state.errors={}
    todo=items if start else [x for x in items if x[0] in st.session_state.errors]
    progress=st.progress(0)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,(item,result) in enumerate(zip(todo,pool.map(lambda x:scan(x,window),todo))):
            row,d,err=result; code=item[0]
            if err:st.session_state.errors[code]=err
            else:st.session_state.results[code]=(row,d);st.session_state.errors.pop(code,None)
            progress.progress((i+1)/max(1,len(todo)))
if not st.session_state.get('results'):st.info('请开始扫描。')
if st.session_state.get('errors'):st.warning('\n'.join(st.session_state.errors.values()))
if st.session_state.get('results'):
    results=st.session_state.results; table=pd.DataFrame([v[0] for v in results.values()]); table['日期核验']=np.where(table['日期']==str(expected),'一致','需核验'); table['区域变化']=table['1日前区域'].astype(str)+' → '+table['区域'].astype(str)
    st.metric('成功股票',len(table)); st.bar_chart(table['区域'].value_counts()); st.warning('日期不一致可能是停牌、非交易日或数据延迟；不应作为当日信号。')
    tabs=st.tabs(['山河总览','个股迁徙','历史回测'])
    with tabs[0]:
        zones=st.multiselect('筛选区域',list(COLORS),default=list(COLORS)); st.dataframe(table[table['区域'].isin(zones)].round(2),hide_index=True); st.download_button('导出 V35 CSV',table.to_csv(index=False).encode('utf-8-sig'),'V35_山河迁徙.csv','text/csv')
    with tabs[1]:
        code=st.selectbox('选择股票',list(results),format_func=lambda k:k+' '+results[k][0]['名称']); d=results[code][1]; count=st.slider('显示交易日',30,300,120); v=d.tail(count)
        fig=make_subplots(rows=2,cols=1,shared_xaxes=True,row_heights=[.65,.35]); fig.add_trace(go.Candlestick(x=v['日期'],open=v['开盘'],high=v['最高'],low=v['最低'],close=v['收盘'],increasing_line_color='red',decreasing_line_color='green',name='日K'),row=1,col=1)
        for n in (12,27,135):fig.add_trace(go.Scatter(x=v['日期'],y=v[f'RSI{n}'],name=f'RSI{n}'),row=2,col=1)
        for _,g in v.groupby(v['区域'].ne(v['区域'].shift()).cumsum()):
            zone=g['区域'].iloc[0]
            if zone in COLORS:fig.add_vrect(x0=g['日期'].iloc[0]-pd.Timedelta(hours=12),x1=g['日期'].iloc[-1]+pd.Timedelta(hours=12),fillcolor=COLORS[zone],opacity=.14,line_width=0,layer='below',row=1,col=1)
        fig.update_layout(height=650,xaxis_rangeslider_visible=False); st.plotly_chart(fig,use_container_width=True); st.dataframe(d[['日期','区域','持续天数','回春评分','山顶风险']].tail(20).iloc[::-1],hide_index=True)
    with tabs[2]:
        st.caption('区域首次迁入后次日开盘买入，持有指定交易日收盘退出；仅统计完整样本。未计费用、涨跌停成交限制，样本可重叠，非组合收益。')
        bt=pd.DataFrame([r for _,d in results.values() for r in backtest(d)])
        if not bt.empty:
            summary=bt.groupby(['区域','周期']).agg(样本=('胜','size'),平均收益=('收益%','mean'),中位收益=('收益%','median'),胜率=('胜','mean'),平均最大回撤=('最大回撤%','mean'),最差最大回撤=('最大回撤%','min')).reset_index();summary['胜率']*=100;st.dataframe(summary.round(2),hide_index=True);st.download_button('导出回测',summary.to_csv(index=False).encode('utf-8-sig'),'V35_回测.csv')
        else:st.info('暂无完整回测样本')
