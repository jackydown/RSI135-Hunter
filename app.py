import streamlit as st
import pandas as pd
import numpy as np
import requests
import re
from concurrent.futures import ThreadPoolExecutor
import plotly.graph_objects as go
from plotly.subplots import make_subplots
st.set_page_config(page_title='RSI135猎手 V3.6 山河轮回',layout='wide')
DEFAULT='000768 000066 000776 000166 002415 000625 002230 000100 002142 000661 002050 002601 600031 002252 000001 000002 000063 000725 000938 000977 002049 002156 002179 002185 002241 002371 002463 002475 002600 002938 003816 300033 300059 300124 300136 300223 300308 300394 300433 300502 600036 600050 600089 600111 600460 600519 600570 600584 601318 601899'
@st.cache_data(ttl=900,show_spinner=False)
def fetch(code):
    symbol=('sh' if code.startswith('6') else 'sz')+code
    errors=[]
    for host in ['web.ifzq.gtimg.cn','proxy.finance.qq.com','web.ifzq.gtimg.cn']:
        try:
            r=requests.get(f'https://{host}/appstock/app/fqkline/get',params={'param':f'{symbol},day,,,1000,qfq'},headers={'User-Agent':'Mozilla/5.0'},timeout=12); r.raise_for_status()
            j=r.json()['data'][symbol]; rows=j.get('qfqday')
            if not rows: raise ValueError('无前复权数据')
            d=pd.DataFrame([x[:6] for x in rows],columns=['日期','开','收','高','低','量']); d['日期']=pd.to_datetime(d['日期']); d=d.drop_duplicates('日期').sort_values('日期').set_index('日期'); d=d.astype(float)
            if len(d)<300 or not np.isfinite(d.to_numpy()).all() or (d[['开','收','高','低']]<=0).any().any(): raise ValueError('历史不足或价格异常')
            return d,j.get('qt',{}).get(symbol,['',code])[1],host
        except Exception as e: errors.append(str(e))
    raise RuntimeError(' / '.join(errors))
def rsi(s,n):
    delta=s.diff(); a=delta.clip(lower=0); b=-delta.clip(upper=0)
    def smooth(x):
        y=x.copy(); y.iloc[:n]=np.nan; y.iloc[n]=x.iloc[1:n+1].mean(); return y.ewm(alpha=1/n,adjust=False).mean()
    a,b=smooth(a),smooth(b); return (100-100/(1+a/b)).mask((a==0)&(b==0),50)
def calculate(d):
    d=d.copy()
    for n in (12,27,135): d[f'RSI{n}']=rsi(d['收'],n)
    for n in (27,135): d[f'P{n}']=d[f'RSI{n}'].rolling(252,min_periods=120).apply(lambda x:100*np.mean(x<=x[-1]),raw=True)
    a,b,c,p=d.RSI12,d.RSI27,d.RSI135,d.P135
    low=(p<=25)|(c<=40); high=(p>=80)|(c>=60)
    d['区域']=np.select([high&(a<b),high&(a>=70),high,low&(a>b)&(b>b.shift(5)),low&(a>a.shift(5)),low&(a<=35),a<b,a>b],['山顶衰退','山顶钝化','山顶预警','山谷确认','山谷修复','幽谷寻踪','弱势下探','顺势登山'],default='中位观察')
    d.loc[d.P135.isna(),'区域']='预热期'
    d['持续天数']=d.groupby(d['区域'].ne(d['区域'].shift()).cumsum()).cumcount()+1
    d['买区']=d['区域'].isin(['幽谷寻踪','山谷修复','山谷确认']); d['卖区']=d['区域'].str.startswith('山顶')
    return d
def events(d):
    out=[]
    for kind in ['买区','卖区']:
        mask=d[kind]&~d[kind].shift(1,fill_value=False)
        for i in np.flatnonzero(mask.to_numpy()):
            for h in [5,10,20,30]:
                if i+h>=len(d): continue
                entry=d['开'].iloc[i+1]; path=d['收'].iloc[i+1:i+h+1]/entry-1
                curve=np.r_[1,1+path.to_numpy()]; dd=(curve/np.maximum.accumulate(curve)-1).min()
                out.append({'日期':d.index[i],'信号':kind,'周期':h,'收益%':100*path.iloc[-1],'最大回撤%':100*dd})
    return pd.DataFrame(out)
def worker(code):
    try:
        d,name,host=fetch(code); return code,name,host,calculate(d),None
    except Exception as e: return code,code,'',None,str(e)
st.title('RSI135猎手 V3.6 · 山河轮回')
st.caption('区间研究 · RSI12 / 27 / 135 · 实验版，不构成投资建议')
with st.form('scan'):
    raw=st.text_area('股票代码（最多50只）',DEFAULT,height=130)
    expected=st.date_input('预期最新交易日（节假日请手动调整）')
    run=st.form_submit_button('开始扫描',use_container_width=True)
if run:
    codes=list(dict.fromkeys(re.findall(r'(?<!\d)(?:[036]\d{5})(?!\d)',raw)))[:50]
    if not codes: st.error('请输入有效六位代码')
    else:
        results=[]; bar=st.progress(0)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i,r in enumerate(pool.map(worker,codes)):
                results.append(r); bar.progress((i+1)/len(codes))
        st.session_state['results']=results; st.session_state['expected']=str(expected)
if 'results' in st.session_state:
    results=st.session_state.results; expected=st.session_state.expected; good={}; summary=[]; errors=[]; all_events=[]; tracks=[]
    for code,name,host,d,err in results:
        if err: errors.append({'代码':code,'错误':err}); continue
        good[code]=(name,d); last=d.iloc[-1]; date=str(d.index[-1].date()); summary.append({'代码':code,'名称':name,'价格':last['收'],'区域':last['区域'],'持续天数':last['持续天数'],'RSI短':last.RSI12,'RSI中':last.RSI27,'RSI长':last.RSI135,'长线百分位':last.P135,'日期':date,'日期核验':'一致' if date==expected else '不一致','历史根数':len(d),'数据源':host})
        e=events(d)
        if not e.empty: all_events.append(e.assign(代码=code,名称=name))
        tracks.append(d.tail(60).reset_index().assign(代码=code,名称=name))
    st.write(f'请求 {len(results)} 只 · 成功 {len(good)} 只 · 失败 {len(errors)} 只')
    if errors: st.dataframe(pd.DataFrame(errors))
    if good:
        s=pd.DataFrame(summary); st.dataframe(s,use_container_width=True,hide_index=True); st.download_button('导出扫描结果',s.to_csv(index=False).encode('utf-8-sig'),'V36_山河轮回.csv')
        if (s['日期核验']!='一致').any(): st.warning('存在行情日期不一致，勿将旧行情当作今日信号。')
        code=st.selectbox('单股研究',list(good),format_func=lambda x:x+' '+good[x][0]); name,d=good[code]; t=d.tail(60)
        fig=make_subplots(rows=2,cols=1,shared_xaxes=True,row_heights=[.55,.45]); fig.add_trace(go.Candlestick(x=t.index,open=t['开'],high=t['高'],low=t['低'],close=t['收'],increasing_line_color='red',decreasing_line_color='green',name='K线'),row=1,col=1)
        for n in [12,27,135]: fig.add_trace(go.Scatter(x=t.index,y=t[f'RSI{n}'],name=f'RSI{n}'),row=2,col=1)
        for y in [30,70]: fig.add_hline(y=y,row=2,col=1,line_dash='dot')
        fig.update_layout(height=530,xaxis_rangeslider_visible=False,margin=dict(l=5,r=5,t=15,b=5)); st.plotly_chart(fig,use_container_width=True)
        st.subheader('60日迁徙'); st.dataframe(t[['区域','持续天数','RSI12','RSI27','RSI135']].iloc[::-1]); st.bar_chart(t['区域'].value_counts()); st.download_button('导出全部60日轨迹',pd.concat(tracks).to_csv(index=False).encode('utf-8-sig'),'V36_迁徙轨迹.csv')
        st.subheader('历史区间回测'); st.caption('首次进入区间后下一交易日开盘为基准，持有至第N日收盘。卖区收益为后续股价变化，不是做空收益。未计费用、滑点及涨跌停限制；样本可能重叠。')
        if all_events:
            e=pd.concat(all_events); scope=st.radio('回测范围',['当前股票','全部股票'],horizontal=True); q=e[e['代码']==code] if scope=='当前股票' else e
            if not q.empty:
                q=q.assign(上涨=q['收益%']>0,下跌=q['收益%']<0); stats=q.groupby(['信号','周期']).agg(样本=('收益%','size'),平均收益=('收益%','mean'),中位收益=('收益%','median'),上涨率=('上涨','mean'),下跌率=('下跌','mean'),最差回撤=('最大回撤%','min')).reset_index(); stats[['上涨率','下跌率']]*=100; st.dataframe(stats.round(2),hide_index=True)
            st.download_button('导出全部回测明细',e.to_csv(index=False).encode('utf-8-sig'),'V36_回测.csv')
        else: st.info('没有已完成的历史信号样本')
