import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
from concurrent.futures import ThreadPoolExecutor

st.set_page_config(page_title='RSI135 V3.7 山河拐点',layout='wide')
DEFAULT='000001 000002 000063 000066 000100 000725 000938 002049 002130 002156 002185 002230 002261 002273 002281 002371 002405 002415 002436 002463 002475 002600 002657 002916 300033 300059 300115 300136 300166 300223 300229 300253 300308 300339 300373 300394 300418 300442 300474 300502 300604 600050 600100 600171 600460 600584 600570 600588 601138 603019'
@st.cache_data(ttl=1800,show_spinner=False)
def fetch(code):
    symbol=('sh' if code.startswith('6') else 'sz')+code
    errors=[]
    for host in ['web.ifzq.gtimg.cn','web.sqt.gtimg.cn']:
        try:
            r=requests.get(f'https://{host}/appstock/app/fqkline/get',params={'param':f'{symbol},day,,,1000,qfq'},timeout=12); r.raise_for_status()
            obj=r.json()['data'][symbol]; rows=obj.get('qfqday') or obj.get('day')
            if not rows: raise ValueError('无日线')
            d=pd.DataFrame([x[:6] for x in rows],columns=['日期','开盘','收盘','最高','最低','成交量'])
            d['日期']=pd.to_datetime(d['日期']); d=d.set_index('日期').sort_index(); d=d[~d.index.duplicated()]
            d=d.apply(pd.to_numeric,errors='coerce').dropna(); d=d[(d['收盘']>0)&(d['最低']>0)]
            if len(d)<200: raise ValueError('历史不足200日')
            return d, obj.get('qt',{}).get(symbol,[None,code])[1]
        except Exception as e: errors.append(str(e))
    raise ValueError('; '.join(errors))

def rsi(s,n):
    delta=s.diff(); a=delta.clip(lower=0).ewm(alpha=1/n,adjust=False,min_periods=n).mean(); b=(-delta.clip(upper=0)).ewm(alpha=1/n,adjust=False,min_periods=n).mean()
    return (100-100/(1+a/b)).mask((a==0)&(b==0),50)

def model(d,lo,hi,window):
    d=d.copy(); p=d['收盘']
    for n in (12,27,135): d[f'RSI{n}']=rsi(p,n)
    a,b,c=[d[f'RSI{n}'] for n in (12,27,135)]
    low=a.rolling(window,min_periods=window).min()<=lo; high=a.rolling(window,min_periods=window).max()>=hi
    up=(a>b)&(a.shift()<=b.shift()); down=(a<b)&(a.shift()>=b.shift())
    buy=low&up&(b.diff(3)>=0)&(c.diff(5)>=-1)&(a<60)
    sell=high&down&(b.diff(3)<=0)&(a>40)
    d['状态']=np.select([buy,sell,(a<=lo)&(a.diff(3)<0),(a>=hi)&(a.diff(3)>=0),low&(a.diff(3)>0),high&(a.diff(3)<0)],['买入候选','卖出候选','深度超卖','强势超买','底部孕育','顶部预警'],default='中性')
    d['信号']=''; last={'买区':-1000,'卖区':-1000}
    for i in range(len(d)):
        k='买区' if buy.iloc[i] else '卖区' if sell.iloc[i] else ''
        if k and i-last[k]>=window:
            d.iloc[i,d.columns.get_loc('信号')]=k; last[k]=i
    return d

def backtest(d,code,name,cost):
    out=[]
    for i in np.flatnonzero(d['信号'].ne('').to_numpy()):
        if i+1>=len(d): continue
        entry=d['开盘'].iloc[i+1]; kind=d['信号'].iloc[i]
        for n in (5,10,20,30,60,90):
            if i+n>=len(d): continue
            seg=d.iloc[i+1:i+n+1]; ret=(seg['收盘'].iloc[-1]/entry-1)*100
            out.append({'代码':code,'名称':name,'日期':d.index[i].date(),'信号':kind,'周期':n,'收益%':ret,'买区净收益%':ret-cost if kind=='买区' else np.nan,'最大不利波动%':(seg['最低'].min()/entry-1)*100,'最大有利波动%':(seg['最高'].max()/entry-1)*100})
    return out

st.title('RSI135猎手 V3.7 · 山河拐点')
st.caption('日线研究工具｜区域迁徙确认｜腾讯前复权行情｜非交易指令')
raw=st.text_area('股票代码（默认50只，可替换）',DEFAULT)
with st.expander('模型参数'):
    lo=st.slider('超卖阈值',15,40,30); hi=st.slider('超买阈值',60,85,70); window=st.slider('区域记忆及同类信号冷却（日）',5,40,15); cost=st.number_input('买区双边成本（%）',0.,2.,0.2,0.05)
if st.button('开始扫描与回测',type='primary'):
    import re
    codes=list(dict.fromkeys(re.findall(r'(?<!\d)(?:000|001|002|003|300|301|600|601|603|605)\d{3}(?!\d)',raw)))[:100]
    results={}; errors=[]; progress=st.progress(0)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures={code:pool.submit(fetch,code) for code in codes}
        for i,(code,f) in enumerate(futures.items()):
            try:
                d,name=f.result(); results[code]=(model(d,lo,hi,window),name)
            except Exception as e: errors.append({'代码':code,'错误':str(e)})
            progress.progress((i+1)/len(codes))
    st.session_state['scan']=(results,errors,cost)
if 'scan' in st.session_state:
    results,errors,cost=st.session_state['scan']; summary=[]; records=[]; tracks=[]
    st.write(f'成功 {len(results)} 只，失败 {len(errors)} 只')
    if errors: st.dataframe(pd.DataFrame(errors))
    for code,(d,name) in results.items():
        row=d.iloc[-1]; summary.append({'代码':code,'名称':name,'行情日期':d.index[-1].date(),'收盘':row['收盘'],'RSI12':row['RSI12'],'RSI27':row['RSI27'],'RSI135':row['RSI135'],'状态':row['状态'],'信号':row['信号']}); records.extend(backtest(d,code,name,cost)); t=d.loc[d['状态'].ne(d['状态'].shift()),['状态','信号','RSI12','RSI27','RSI135']].reset_index(); t['代码']=code; tracks.append(t)
    def export(df,label,file):
        st.download_button(label,df.to_csv(index=False).encode('utf-8-sig'),file,'text/csv')
    if summary:
        s=pd.DataFrame(summary); st.dataframe(s,use_container_width=True); export(s,'下载山河图','V37_山河图.csv'); export(pd.concat(tracks),'下载迁徙轨迹','V37_迁徙轨迹.csv')
        code=st.selectbox('查看个股',list(results)); d,name=results[code]; st.subheader(name); st.line_chart(d[['收盘']].tail(250)); st.line_chart(d[['RSI12','RSI27','RSI135']].tail(250)); st.dataframe(d.loc[d['信号'].ne('')].tail(30))
    if records:
        b=pd.DataFrame(records); st.subheader('历史信号事件回测'); st.caption('信号次日开盘入场，观察期末收盘计价；卖区收益为后续股价变化。非配对资金曲线；可能存在重叠样本。最大不利波动以入场价为基准，并非峰谷回撤。')
        g=b.assign(方向命中=np.where(b['信号'].eq('买区'),b['买区净收益%']>0,b['收益%']<0)).groupby(['信号','周期']).agg(样本数=('收益%','size'),平均收益=('收益%','mean'),方向命中率=('方向命中','mean'),平均不利波动=('最大不利波动%','mean'),平均有利波动=('最大有利波动%','mean')).reset_index(); g['方向命中率']*=100; st.dataframe(g); export(b,'下载回测明细','V37_回测.csv'); export(g,'下载回测汇总','V37_回测汇总.csv')
    st.warning('请核对行情日期；盘中日线可能未完成。参数修改后需重新扫描。历史结果不代表未来表现。')
