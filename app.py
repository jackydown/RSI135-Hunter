import streamlit as st
import pandas as pd
import numpy as np
import requests
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import time
from concurrent.futures import ThreadPoolExecutor

st.set_page_config(page_title='RSI135 V4.0 山河轮回 · 专业图表版',layout='wide')
DEFAULT='000021 300346 300655 000063 000066 000100 002049 002156 002230 002371 300033 300136 300308 600584 603019'
MAX_STOCKS=15
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import Lock
BS_LOCK=Lock()
NAMES={"000021":"深科技","300346":"南大光电","300655":"晶瑞电材"}
import io
COLS=['日期','开盘','收盘','最高','最低','成交量']
CACHE=Path('.rsi_cache')
def validate(d, expected):
    d=d[COLS].copy(); d['日期']=pd.to_datetime(d['日期'],errors='raise')
    d=d.set_index('日期').sort_index().tail(1000)
    d=d.apply(pd.to_numeric,errors='raise')
    if len(d)<200 or d.index.has_duplicates or not np.isfinite(d.to_numpy()).all(): raise ValueError('历史不足或数据异常')
    if (d[['开盘','收盘','最高','最低']]<=0).any().any() or (d['成交量']<0).any(): raise ValueError('价格或成交量异常')
    if ((d['最高']<d[['开盘','收盘','最低']].max(axis=1)) | (d['最低']>d[['开盘','收盘']].min(axis=1))).any(): raise ValueError('OHLC异常')
    if d.index[-1].date()!=expected: raise ValueError(f'末日 {d.index[-1].date()} 与指定交易日 {expected} 不符')
    return d

def fetch(code,expected,uploads,allow_cache,token=""):
    symbol=('sh' if code.startswith('6') else 'sz')+code
    errors=[]
    sources=[('BaoStock','baostock'),('新浪','akshare'),('Tushare','tushare'),('腾讯','web.ifzq.gtimg.cn'),('东方财富','push2his.eastmoney.com'),('腾讯','web.sqt.gtimg.cn'),('东方财富','63.push2his.eastmoney.com')]
    sources=sources[3:]+sources[:3]
    for provider,host in sources:
        try:
            headers={'User-Agent':'Mozilla/5.0','Referer':'https://gu.qq.com/' if provider=='腾讯' else 'https://quote.eastmoney.com/','Accept':'application/json,*/*'}
            if provider=='BaoStock':
                import baostock as bs
                with BS_LOCK:
                    login=bs.login()
                    if login.error_code!='0': raise ValueError(login.error_msg)
                    try:
                        q=bs.query_history_k_data_plus(symbol[:2]+'.'+code,'date,open,close,high,low,volume',start_date=str(expected-timedelta(days=1800)),end_date=str(expected),frequency='d',adjustflag='2')
                        if q.error_code!='0': raise ValueError(q.error_msg)
                        rows=[]
                        while q.next(): rows.append(q.get_row_data())
                    finally: bs.logout()
                name=NAMES.get(code,code)
            elif provider=='新浪':
                import akshare as ak
                f=ak.stock_zh_a_daily(symbol=symbol,start_date=(expected-timedelta(days=1800)).strftime('%Y%m%d'),end_date=expected.strftime('%Y%m%d'),adjust='qfq')
                rows=f[['date','open','close','high','low','volume']].values.tolist(); name=NAMES.get(code,code)
            elif provider=='Tushare':
                if not token: continue
                import tushare as ts
                f=ts.pro_bar(api=ts.pro_api(token),ts_code=code+'.'+symbol[:2].upper(),adj='qfq',start_date=(expected-timedelta(days=1800)).strftime('%Y%m%d'),end_date=expected.strftime('%Y%m%d'))
                if f is None or f.empty: raise ValueError('无数据或权限不足')
                f['trade_date']=pd.to_datetime(f['trade_date'],format='%Y%m%d'); rows=f[['trade_date','open','close','high','low','vol']].values.tolist(); name=NAMES.get(code,code)
            elif provider=='腾讯':
                r=requests.get(f'https://{host}/appstock/app/fqkline/get',params={'param':f'{symbol},day,,{expected},1000,qfq'},headers=headers,timeout=(5,12)); r.raise_for_status()
                obj=r.json()['data'][symbol]; rows=obj.get('qfqday'); name=obj.get('qt',{}).get(symbol,[None,code])[1]
            else:
                r=requests.get(f'https://{host}/api/qt/stock/kline/get',params={'secid':('1.' if symbol.startswith('sh') else '0.')+code,'fields1':'f1,f2,f3,f4,f5,f6','fields2':'f51,f52,f53,f54,f55,f56','klt':101,'fqt':1,'beg':'0','end':expected.strftime('%Y%m%d'),'lmt':1000,'ut':'fa5fd1943c7b386f172d6893dbbd1d0c'},headers=headers,timeout=(5,12)); r.raise_for_status()
                obj=r.json()['data']; name=obj['name']
                if str(obj['code'])!=code: raise ValueError('代码不符')
                rows=[x.split(',') for x in obj['klines']]
            if not rows: raise ValueError('无明确前复权日线')
            d=validate(pd.DataFrame([x[:6] for x in rows],columns=COLS),expected)
            source=provider+' / '+host
            try:
                CACHE.mkdir(exist_ok=True); tmp=CACHE/(code+'.tmp'); d.reset_index().assign(代码=code,名称=name,复权='前复权',来源=source).to_csv(tmp,index=False); tmp.replace(CACHE/(code+'.csv'))
            except OSError: pass
            return d,name,source,errors
        except Exception as e: errors.append(f'{provider}/{host}: {e}')
    for label,raw in [('手动CSV',uploads.get(code)),('磁盘缓存',None)]:
        try:
            if label=='磁盘缓存':
                if not allow_cache or not (CACHE/(code+'.csv')).exists(): continue
                raw=(CACHE/(code+'.csv')).read_bytes()
            if raw is None: continue
            f=pd.read_csv(io.BytesIO(raw),dtype={'代码':str})
            if not {'代码','复权'}.issubset(f.columns) or not f['代码'].eq(code).all() or not f['复权'].eq('前复权').all(): raise ValueError('代码或前复权声明不符')
            d=validate(f,expected); name=str(f['名称'].iloc[-1]) if '名称' in f else code
            return d,name,label,errors
        except Exception as e: errors.append(f'{label}: {e}')
    raise ValueError(' | '.join(errors))

def rsi(s,n):
    delta=s.diff(); a=delta.clip(lower=0).ewm(alpha=1/n,adjust=False,min_periods=n).mean(); b=(-delta.clip(upper=0)).ewm(alpha=1/n,adjust=False,min_periods=n).mean()
    return (100-100/(1+a/b)).mask((a==0)&(b==0),50)

def model(d,lo,hi,window):
    d=d.copy(); p=d['收盘']
    for n in (12,27,135): d[f'RSI{n}']=rsi(p,n)
    a,b,c=[d[f'RSI{n}'] for n in (12,27,135)]
    low=a.rolling(window,min_periods=window).min()<=lo; high=a.rolling(window,min_periods=window).max()>=hi
    ma=p.rolling(20).mean(); longma=p.rolling(60).mean()
    ready=c.notna() & c.shift(5).notna()
    protect=(c>=50)&(c.diff(5)>=0)&(p>=longma)
    buy=ready&low&(a>b)&(a>lo)&(b.diff(3)>=0)&(c.diff(5)>=-1)&(p>ma)&(a<60)
    weak=high&(a<b)&(b.diff(3)<0)
    sell=ready&weak&(~protect)&(c.diff(5)<0)&(p<ma)&(p.shift()<ma.shift())
    d['趋势保护']=protect
    d['状态']=np.select([~ready,sell,buy,high&protect,weak,a>=hi,a<=lo,low&(a.diff(3)>0)],['预热','高位衰退确认','低位复苏确认','高位趋势保护','顶部预警','强势超买','深度超卖','底部企稳'],default='趋势运行')
    d['信号']=''; last={'买区':-1000,'卖区':-1000}
    for i in range(len(d)):
        k='买区' if buy.iloc[i] else '卖区' if sell.iloc[i] else ''
        if k and i-last[k]>=window:
            d.iloc[i,d.columns.get_loc('信号')]=k; last[k]=i
    return d

def paired(d,code,name,cost):
    out=[]; entry=None
    for i in range(1,len(d)):
        sig=d['信号'].iloc[i-1]; price=d['开盘'].iloc[i]
        if d['成交量'].iloc[i]<=0 or d['最高'].iloc[i]==d['最低'].iloc[i]: continue
        if entry is None and sig=='买区': entry=i
        elif entry is not None and sig=='卖区':
            start=d['开盘'].iloc[entry]; path=np.r_[start,d['收盘'].iloc[entry:i].values,price]; dd=(path/np.maximum.accumulate(path)-1).min()*100
            out.append({'代码':code,'名称':name,'买入日期':d.index[entry].date(),'卖出日期':d.index[i].date(),'持有交易日':i-entry,'净收益%':(price/start-1)*100-cost,'峰谷回撤%':dd,'状态':'已平仓'}); entry=None
    if entry is not None:
        start=d['开盘'].iloc[entry]; path=np.r_[start,d['收盘'].iloc[entry:].values]; dd=(path/np.maximum.accumulate(path)-1).min()*100
        out.append({'代码':code,'名称':name,'买入日期':d.index[entry].date(),'卖出日期':None,'持有交易日':len(d)-1-entry,'净收益%':(path[-1]/start-1)*100-cost,'峰谷回撤%':dd,'状态':'未平仓估值'})
    return out

def backtest(d,code,name,cost):
    out=[]
    for i in np.flatnonzero(d['信号'].ne('').to_numpy()):
        if i+1>=len(d): continue
        entry=d['开盘'].iloc[i+1]; kind=d['信号'].iloc[i]
        for n in (5,10,20,30,60,90,120,180):
            if i+n>=len(d): continue
            seg=d.iloc[i+1:i+n+1]; ret=(seg['收盘'].iloc[-1]/entry-1)*100
            out.append({'代码':code,'名称':name,'日期':d.index[i].date(),'信号':kind,'周期':n,'收益%':ret,'买区净收益%':ret-cost if kind=='买区' else np.nan,'最大不利波动%':(seg['最低'].min()/entry-1)*100,'最大有利波动%':(seg['最高'].max()/entry-1)*100})
    return out

def chart(d,code,name,lo,hi):
    period=st.radio('图表周期',['日线','周线','月线'],horizontal=True,key='period_'+code)
    count=st.selectbox('显示交易日',[60,120,250,500,1000],index=2,key='count_'+code)
    x=d.copy()
    for n in (20,60,120): x[f'MA{n}']=x['收盘'].rolling(n).mean()
    if period!='日线':
        rule='W-FRI' if period=='周线' else 'MS'
        agg={'开盘':'first','收盘':'last','最高':'max','最低':'min','成交量':'sum','状态':'last'}
        for k in ['RSI12','RSI27','RSI135','MA20','MA60','MA120']: agg[k]='last'
        x['实际日期']=x.index; agg['实际日期']='last'
        x=x.resample(rule).agg(agg).dropna(subset=['收盘']).set_index('实际日期')
    x=x.loc[x.index>=d.tail(count).index[0]].copy()
    fig=make_subplots(rows=3,cols=1,shared_xaxes=True,vertical_spacing=.035,row_heights=[.52,.16,.32])
    fig.add_trace(go.Candlestick(x=x.index,open=x['开盘'],high=x['最高'],low=x['最低'],close=x['收盘'],name='K线',increasing_line_color='#ef5350',decreasing_line_color='#26a69a'),row=1,col=1)
    for n,color in [(20,'#f1c453'),(60,'#bd86ef'),(120,'#d5dbe5')]:
        fig.add_trace(go.Scatter(x=x.index,y=x[f'MA{n}'],name=f'MA{n}',line=dict(color=color,width=1)),row=1,col=1)
    fig.add_trace(go.Bar(x=x.index,y=x['成交量'],name='成交量',marker_color=np.where(x['收盘']>=x['开盘'],'#ef5350','#26a69a')),row=2,col=1)
    for n,color in [(12,'#f1c453'),(27,'#e589d5'),(135,'#51a9ff')]:
        fig.add_trace(go.Scatter(x=x.index,y=x[f'RSI{n}'],name=f'RSI{n}',line=dict(color=color,width=2.5 if n==135 else 1.5)),row=3,col=1)
    for bottom,top,color in [(0,min(20,lo),'#176a50'),(min(20,lo),lo,'#308d73'),(hi,max(80,hi),'#b87935'),(max(80,hi),100,'#c53939')]:
        if top>bottom: fig.add_hrect(y0=bottom,y1=top,fillcolor=color,opacity=.15,line_width=0,row=3,col=1)
    for level in sorted(set([20,lo,50,hi,80])): fig.add_hline(y=level,line_dash='dot',line_color='#718096',opacity=.65,row=3,col=1)
    view=d.loc[d.index>=x.index[0]]
    states={'深度超卖':'#25896a','底部企稳':'#25896a','低位复苏确认':'#25896a','顶部预警':'#d49a39','高位衰退确认':'#d94c4c','高位趋势保护':'#507cb5'}
    groups=view['状态'].ne(view['状态'].shift()).cumsum()
    for _,g in view.groupby(groups):
        color=states.get(g['状态'].iloc[0]); end=g.index[-1]+pd.Timedelta(hours=18)
        if color: fig.add_vrect(x0=g.index[0]-pd.Timedelta(hours=12),x1=end,fillcolor=color,opacity=.12,line_width=0,row=1,col=1)
    for kind,color,symbol in [('买区','#39d5a0','triangle-up'),('卖区','#ff7474','triangle-down')]:
        q=view[view['信号']==kind]; fig.add_trace(go.Scatter(x=q.index,y=q['最低']*.98 if kind=='买区' else q['最高']*1.02,mode='markers',name=kind,marker=dict(color=color,symbol=symbol,size=10)),row=1,col=1)
    fig.update_layout(template='plotly_dark',height=680,margin=dict(l=5,r=5,t=15,b=10),hovermode='x unified',legend=dict(orientation='h',y=1.02,font=dict(size=10)),dragmode='pan',uirevision=code+period+str(count))
    fig.update_xaxes(rangeslider_visible=False,showspikes=True,spikemode='across',spikesnap='cursor',rangebreaks=[dict(bounds=['sat','mon'])] if period=='日线' else [])
    fig.update_yaxes(side='right',fixedrange=False,showgrid=True)
    fig.update_yaxes(range=[0,100],row=3,col=1)
    st.plotly_chart(fig,use_container_width=True,config={'scrollZoom':True,'displaylogo':False})
    st.caption('绿底：超卖或修复；橙底：顶部预警；红底：衰退；蓝底：趋势保护。周/月K线仅聚合日线，RSI及均线仍为日线期末值；未完成周/月也显示。')

st.title('RSI135猎手 V4.0 · 山河轮回 · 专业图表版')
st.caption('日线研究工具｜区域迁徙确认｜多源前复权行情｜非交易指令')
today=datetime.now(timezone(timedelta(hours=8))).date()
expected=st.date_input('指定最新完整交易日（节假日或盘中请手动修改）',today-timedelta(days=1),max_value=today)
allow_cache=st.checkbox('接口失败时允许使用同日期磁盘缓存',value=True)
uploaded=st.file_uploader('备用前复权CSV（文件名为六位代码.csv；需含代码、复权、日期、开盘、收盘、最高、最低、成交量）',type=['csv'],accept_multiple_files=True)
uploads={Path(f.name).stem:f.getvalue() for f in uploaded}
mode=st.radio('扫描范围',['15股批量分析','三股连接测试','自定义'])
raw=st.text_area('股票代码（最多15只，重复代码自动合并）',DEFAULT if mode=='15股批量分析' else '000021 300346 300655',key='codes_'+mode)
token=st.text_input('Tushare Token（可选）',type='password')
with st.expander('模型参数'):
    lo=st.slider('超卖阈值',15,40,30); hi=st.slider('超买阈值',60,85,70); window=st.slider('区域记忆及同类信号冷却（日）',5,40,15); cost=st.number_input('买区双边成本（%）',0.,2.,0.2,0.05)
if st.button('开始扫描与回测',type='primary'):
    import re
    codes=list(dict.fromkeys(re.findall(r'(?<!\d)(?:000|001|002|003|300|301|600|601|603|605)\d{3}(?!\d)',raw)))
    limit=3 if mode=='三股连接测试' else MAX_STOCKS
    if len(codes)>limit:
        st.error(f'当前模式最多允许 {limit} 只股票，已输入 {len(codes)} 只，请删减后重新扫描。'); st.stop()
    results={}; errors=[]; progress=st.progress(0)
    if not codes: st.error("请输入股票代码"); st.stop()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={code:pool.submit(fetch,code,expected,uploads,allow_cache,token) for code in codes}
        for i,(code,f) in enumerate(futures.items()):
            try:
                d,name,source,attempts=f.result(); d=model(d,lo,hi,window); d.attrs["source"]=source; d.attrs["attempts"]=attempts; results[code]=(d,name)
            except Exception as e: errors.append({'代码':code,'错误':str(e)})
            progress.progress((i+1)/len(codes))
    st.session_state['scan']=(results,errors,cost,lo,hi)
if 'scan' in st.session_state:
    results,errors,cost,scan_lo,scan_hi=st.session_state['scan']; summary=[]; records=[]; tracks=[]; trades=[]
    st.write(f'成功 {len(results)} 只，失败 {len(errors)} 只')
    if errors:
        st.dataframe(pd.DataFrame(errors)); st.download_button('下载错误报告',pd.DataFrame(errors).to_csv(index=False).encode('utf-8-sig'),'V40_errors.csv','text/csv')
    for code,(d,name) in results.items():
        if d.attrs.get("attempts"):
            with st.expander(f"{code} 备用切换记录"): st.write(d.attrs["attempts"])
        row=d.iloc[-1]; summary.append({'代码':code,'名称':name,'数据源':d.attrs.get('source'),'历史根数':len(d),'行情日期':d.index[-1].date(),'收盘':row['收盘'],'RSI12':row['RSI12'],'RSI27':row['RSI27'],'RSI135':row['RSI135'],'状态':row['状态'],'信号':row['信号']}); records.extend(backtest(d,code,name,cost)); trades.extend(paired(d,code,name,cost)); t=d.loc[d['状态'].ne(d['状态'].shift()),['状态','信号','RSI12','RSI27','RSI135']].reset_index(); t['代码']=code; tracks.append(t)
    def export(df,label,file):
        st.download_button(label,df.to_csv(index=False).encode('utf-8-sig'),file,'text/csv')
    if summary:
        s=pd.DataFrame(summary); st.dataframe(s,use_container_width=True); export(s,'下载山河图','V40_山河图.csv'); export(pd.concat(tracks),'下载迁徙轨迹','V40_迁徙轨迹.csv')
        code=st.selectbox('查看个股',list(results)); d,name=results[code]; st.subheader(name); st.download_button('下载该股前复权历史CSV',d[COLS[1:]].reset_index().assign(代码=code,名称=name,复权='前复权').to_csv(index=False).encode('utf-8-sig'),code+'.csv','text/csv'); chart(d,code,name,scan_lo,scan_hi); st.dataframe(d.loc[d['信号'].ne('')].tail(30))
    if records:
        b=pd.DataFrame(records); st.subheader('历史信号事件回测'); st.caption('信号次日开盘入场，观察期末收盘计价；卖区收益为后续股价变化。非配对资金曲线；可能存在重叠样本。最大不利波动以入场价为基准，并非峰谷回撤。')
        g=b.assign(方向命中=np.where(b['信号'].eq('买区'),b['买区净收益%']>0,b['收益%']<0)).groupby(['信号','周期']).agg(样本数=('收益%','size'),平均收益=('收益%','mean'),中位数收益=('收益%','median'),方向命中率=('方向命中','mean'),平均不利波动=('最大不利波动%','mean'),平均有利波动=('最大有利波动%','mean')).reset_index(); g['方向命中率']*=100; st.dataframe(g); export(b,'下载回测明细','V40_回测.csv'); export(g,'下载回测汇总','V40_回测汇总.csv')
    st.subheader('完整交易闭环（单股独立模拟）')
    if trades:
        t=pd.DataFrame(trades); closed=t[t['状态']=='已平仓']; st.dataframe(t); export(t,'下载交易闭环','V40_交易闭环.csv')
        if len(closed):
            r=closed['净收益%']; wins=r[r>0]; losses=r[r<0]; ratio=wins.mean()/abs(losses.mean()) if len(wins) and len(losses) else np.nan
            stats=pd.DataFrame([{'平仓数':len(r),'胜率%':100*(r>0).mean(),'平均净收益%':r.mean(),'中位数净收益%':r.median(),'盈亏比':ratio,'最差单笔峰谷回撤%':closed['峰谷回撤%'].min()}]); st.dataframe(stats); export(stats,'下载闭环汇总','V40_闭环汇总.csv')
        st.caption('次日开盘模拟成交；跳过零成交量及一字K线，未成交信号不追单。未平仓不计入胜率。回撤按收盘路径估算，非组合回撤；未完整模拟涨跌停、滑点及资金约束。')
    else: st.info('暂无配对交易或未平仓记录')
    st.warning('缓存仅保存在云端实例，重启可能丢失；CSV复权声明由用户负责。请核对行情日期；盘中日线可能未完成。参数修改后需重新扫描。历史结果不代表未来表现。')
