import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
from concurrent.futures import ThreadPoolExecutor

st.set_page_config(page_title='RSI135 V3.8 缅A山河图 · 多源容灾',layout='wide')
DEFAULT='000001 000002 000063 000066 000100 000725 000938 002049 002130 002156 002185 002230 002261 002273 002281 002371 002405 002415 002436 002463 002475 002600 002657 002916 300033 300059 300115 300136 300166 300223 300229 300253 300308 300339 300373 300394 300418 300442 300474 300502 300604 600050 600100 600171 600460 600584 600570 600588 601138 603019'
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

st.title('RSI135猎手 V3.8 · 缅A山河图 · 多源容灾')
st.caption('日线研究工具｜区域迁徙确认｜多源前复权行情｜非交易指令')
today=datetime.now(timezone(timedelta(hours=8))).date()
expected=st.date_input('指定最新完整交易日（节假日或盘中请手动修改）',today-timedelta(days=1),max_value=today)
allow_cache=st.checkbox('接口失败时允许使用同日期磁盘缓存',value=True)
uploaded=st.file_uploader('备用前复权CSV（文件名为六位代码.csv；需含代码、复权、日期、开盘、收盘、最高、最低、成交量）',type=['csv'],accept_multiple_files=True)
uploads={Path(f.name).stem:f.getvalue() for f in uploaded}
mode=st.radio('扫描范围',['三股连接测试','50股压力测试','自定义'])
raw=st.text_area('股票代码',DEFAULT if mode=='50股压力测试' else '000021 300346 300655',key='codes_'+mode)
token=st.text_input('Tushare Token（可选）',type='password')
with st.expander('模型参数'):
    lo=st.slider('超卖阈值',15,40,30); hi=st.slider('超买阈值',60,85,70); window=st.slider('区域记忆及同类信号冷却（日）',5,40,15); cost=st.number_input('买区双边成本（%）',0.,2.,0.2,0.05)
if st.button('开始扫描与回测',type='primary'):
    import re
    codes=list(dict.fromkeys(re.findall(r'(?<!\d)(?:000|001|002|003|300|301|600|601|603|605)\d{3}(?!\d)',raw)))[:100]
    results={}; errors=[]; progress=st.progress(0)
    if not codes: st.error("请输入股票代码"); st.stop()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={code:pool.submit(fetch,code,expected,uploads,allow_cache,token) for code in codes}
        for i,(code,f) in enumerate(futures.items()):
            try:
                d,name,source,attempts=f.result(); d=model(d,lo,hi,window); d.attrs["source"]=source; d.attrs["attempts"]=attempts; results[code]=(d,name)
            except Exception as e: errors.append({'代码':code,'错误':str(e)})
            progress.progress((i+1)/len(codes))
    st.session_state['scan']=(results,errors,cost)
if 'scan' in st.session_state:
    results,errors,cost=st.session_state['scan']; summary=[]; records=[]; tracks=[]
    st.write(f'成功 {len(results)} 只，失败 {len(errors)} 只')
    if errors:
        st.dataframe(pd.DataFrame(errors)); st.download_button('下载错误报告',pd.DataFrame(errors).to_csv(index=False).encode('utf-8-sig'),'V38_errors.csv','text/csv')
    for code,(d,name) in results.items():
        if d.attrs.get("attempts"):
            with st.expander(f"{code} 备用切换记录"): st.write(d.attrs["attempts"])
        row=d.iloc[-1]; summary.append({'代码':code,'名称':name,'数据源':d.attrs.get('source'),'历史根数':len(d),'行情日期':d.index[-1].date(),'收盘':row['收盘'],'RSI12':row['RSI12'],'RSI27':row['RSI27'],'RSI135':row['RSI135'],'状态':row['状态'],'信号':row['信号']}); records.extend(backtest(d,code,name,cost)); t=d.loc[d['状态'].ne(d['状态'].shift()),['状态','信号','RSI12','RSI27','RSI135']].reset_index(); t['代码']=code; tracks.append(t)
    def export(df,label,file):
        st.download_button(label,df.to_csv(index=False).encode('utf-8-sig'),file,'text/csv')
    if summary:
        s=pd.DataFrame(summary); st.dataframe(s,use_container_width=True); export(s,'下载山河图','V38_山河图.csv'); export(pd.concat(tracks),'下载迁徙轨迹','V38_迁徙轨迹.csv')
        code=st.selectbox('查看个股',list(results)); d,name=results[code]; st.subheader(name); st.download_button('下载该股前复权历史CSV',d[COLS[1:]].reset_index().assign(代码=code,名称=name,复权='前复权').to_csv(index=False).encode('utf-8-sig'),code+'.csv','text/csv'); st.line_chart(d[['收盘']].tail(250)); st.line_chart(d[['RSI12','RSI27','RSI135']].tail(250)); st.dataframe(d.loc[d['信号'].ne('')].tail(30))
    if records:
        b=pd.DataFrame(records); st.subheader('历史信号事件回测'); st.caption('信号次日开盘入场，观察期末收盘计价；卖区收益为后续股价变化。非配对资金曲线；可能存在重叠样本。最大不利波动以入场价为基准，并非峰谷回撤。')
        g=b.assign(方向命中=np.where(b['信号'].eq('买区'),b['买区净收益%']>0,b['收益%']<0)).groupby(['信号','周期']).agg(样本数=('收益%','size'),平均收益=('收益%','mean'),方向命中率=('方向命中','mean'),平均不利波动=('最大不利波动%','mean'),平均有利波动=('最大有利波动%','mean')).reset_index(); g['方向命中率']*=100; st.dataframe(g); export(b,'下载回测明细','V38_回测.csv'); export(g,'下载回测汇总','V38_回测汇总.csv')
    st.warning('缓存仅保存在云端实例，重启可能丢失；CSV复权声明由用户负责。请核对行情日期；盘中日线可能未完成。参数修改后需重新扫描。历史结果不代表未来表现。')
