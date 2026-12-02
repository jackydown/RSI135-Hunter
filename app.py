import time, re, json, math, socket
from datetime import datetime, timedelta, timezone
import requests
import streamlit as st
import pandas as pd

st.set_page_config(page_title='RSI135 猎手 V3.0 Cloud Test', layout='wide')
CN=timezone(timedelta(hours=8))
HEAD={'User-Agent':'Mozilla/5.0','Accept':'*/*'}

def fetch(url, params=None, referer='https://gu.qq.com/'):
    with requests.get(url,params=params,headers={**HEAD,'Referer':referer},timeout=(5,10)) as r:
        r.raise_for_status()
        return r.content

def sym(code): return ('sh' if code.startswith('6') else 'sz')+code

def quote(code,source,host):
    s=sym(code)
    if source=='腾讯':
        raw=fetch('https://'+host+'/q='+s).decode('gb18030')
        v=raw.split('"')[1].split('~')
        if v[2]!=code: raise ValueError('股票代码不匹配')
        return v[1],float(v[3]),v[30]
    if source=='东方财富':
        d=json.loads(fetch('https://'+host+'/api/qt/stock/get',{'secid':('1.' if s.startswith('sh') else '0.')+code,'fields':'f57,f58,f43,f59,f86'},'https://quote.eastmoney.com/'))['data']
        if d['f57']!=code: raise ValueError('股票代码不匹配')
        return d['f58'],float(d['f43'])/10**int(d['f59']),datetime.fromtimestamp(int(d['f86']),CN).strftime('%Y-%m-%d %H:%M:%S')
    v=fetch('https://'+host+'/list='+s,referer='https://finance.sina.com.cn/').decode('gb18030').split('"')[1].split(',')
    return v[0],float(v[3]),v[30]+' '+v[31]

def history(code,source,host):
    s=sym(code)
    if source=='腾讯':
        d=json.loads(fetch('https://'+host+'/appstock/app/fqkline/get',{'param':s+',day,,,500,qfq'}))['data'][s]
        rows=d.get('qfqday') or []
    elif source=='东方财富':
        d=json.loads(fetch('https://'+host+'/api/qt/stock/kline/get',{'secid':('1.' if s.startswith('sh') else '0.')+code,'klt':101,'fqt':1,'beg':'0','end':'20500101','lmt':500,'fields1':'f1,f2,f3,f4,f5,f6','fields2':'f51,f52,f53,f54,f55'},'https://quote.eastmoney.com/'))['data']
        rows=[x.split(',') for x in d['klines']]
    else:
        # 新浪公开日线接口未明确保证前复权，仅用于连接诊断。
        d=json.loads(fetch('https://'+host+'/quotes_service/api/json_v2.php/CN_MarketData.getKLineData',{'symbol':s,'scale':240,'ma':'no','datalen':500},'https://finance.sina.com.cn/'))
        rows=[[x['day'],x['open'],x['close'],x['high'],x['low']] for x in d]
    df=pd.DataFrame([x[:5] for x in rows],columns=['date','open','close','high','low'])
    df['date']=pd.to_datetime(df.date,format='%Y-%m-%d',errors='raise')
    for c in ['open','close','high','low']: df[c]=pd.to_numeric(df[c],errors='raise')
    if len(df)<400: raise ValueError(f'历史不足400根：{len(df)}')
    if not df.date.is_monotonic_increasing or df.date.duplicated().any(): raise ValueError('日期乱序或重复')
    for row in df.itertuples():
        if not all(math.isfinite(x) and x>0 for x in (row.open,row.close,row.high,row.low)) or row.high<max(row.open,row.close,row.low) or row.low>min(row.open,row.close): raise ValueError('OHLC异常')
    age=(datetime.now(CN).date()-df.date.iloc[-1].date()).days
    if not 0<=age<=10: raise ValueError(f'行情日期异常：相差{age}天')
    return df

def rsi(c,n):
    result=[None]*len(c)
    if len(c)<=n:return result
    changes=[b-a for a,b in zip(c,c[1:])]
    g=sum(max(x,0) for x in changes[:n])/n; l=sum(max(-x,0) for x in changes[:n])/n
    for i in range(n,len(c)):
        if i>n:
            x=changes[i-1];g=(g*(n-1)+max(x,0))/n;l=(l*(n-1)+max(-x,0))/n
        result[i]=100*g/(g+l) if g+l else 50.0
    return result

ENDPOINTS=[('腾讯','报价','qt.gtimg.cn'),('腾讯','报价','qt.gtimg.com'),('腾讯','日线','web.ifzq.gtimg.cn'),('腾讯','日线','web.ifzq.gtimg.com'),('腾讯','日线','proxy.finance.qq.com'),('东方财富','报价','push2.eastmoney.com'),('东方财富','日线','push2his.eastmoney.com'),('新浪','报价','hq.sinajs.cn'),('新浪','日线','money.finance.sina.com.cn')]

def probe(code,source,kind,host):
    start=time.monotonic(); detail=''; data=None
    try:
        if kind=='报价':
            name,price,stamp=quote(code,source,host)
            if not math.isfinite(price) or price<=0 or not name: raise ValueError('无有效报价')
            dt=pd.to_datetime(stamp,format='%Y%m%d%H%M%S' if source=='腾讯' else '%Y-%m-%d %H:%M:%S',errors='raise')
            age=(datetime.now(CN).date()-dt.date()).days
            if not 0<=age<=10: raise ValueError(f'报价日期异常：{stamp}')
            detail=f'{name} | {price:.2f}元 | {stamp}'
        else:
            data=history(code,source,host)
            detail=f'{len(data)}根 | {data.date.iloc[-1]:%Y-%m-%d}' + (' | 复权未核实' if source=='新浪' else ' | 请求前复权')
        ok=True
    except Exception as e:
        ok=False;detail=f'{type(e).__name__}: {str(e)[:240]}'
    return {'来源':source,'类型':kind,'域名':host,'成功':ok,'耗时秒':round(time.monotonic()-start,2),'详情':detail},data

st.title('RSI135 猎手 V3.0 Cloud Test')
st.caption('云端网络测试版 · 北京时间 '+datetime.now(CN).strftime('%Y-%m-%d %H:%M:%S'))
st.info('仅用于接口诊断，不执行全市场选股。成功表示响应通过基础校验，不代表实时行情或交易日已核实。')
code=st.text_input('测试股票代码', '000001').strip()
rounds=st.selectbox('测试轮数（建议先1轮）',[1,3,5])
if st.button('开始网络测试',type='primary'):
    if not re.fullmatch(r'(?:000|001|002|003|300|301|600|601|603|605)\d{3}',code): st.error('请输入支持的沪深A股6位代码');st.stop()
    logs=[]; histories={}; progress=st.progress(0); status=st.empty(); total=rounds*len(ENDPOINTS)
    for n in range(rounds):
        for source,kind,host in ENDPOINTS:
            status.write(f'第{n+1}轮：{source} {kind} {host}')
            row,data=probe(code,source,kind,host);row['轮次']=n+1;logs.append(row)
            if row['成功'] and data is not None: histories[host]=(source,data)
            progress.progress(len(logs)/total);time.sleep(.35)
        if n+1<rounds:time.sleep(2)
    status.success('测试完成');st.session_state['report']=(code,logs,histories)
if 'report' in st.session_state:
    tested,logs,histories=st.session_state['report'];df=pd.DataFrame(logs)
    st.subheader(f'{tested} 测试报告')
    a,b,c=st.columns(3);a.metric('请求次数',len(df));b.metric('成功率',f'{df.成功.mean():.0%}');c.metric('失败次数',int((~df.成功).sum()))
    summary=df.groupby(['来源','类型','域名'],sort=False).agg(成功率=('成功','mean'),平均耗时秒=('耗时秒','mean')).reset_index();summary['成功率']=summary['成功率'].map(lambda x:f'{x:.0%}')
    st.dataframe(summary,hide_index=True);st.dataframe(df,hide_index=True)
    st.download_button('下载诊断报告 CSV',df.to_csv(index=False).encode('utf-8-sig'),f'network_{tested}.csv','text/csv')
    st.subheader('自动备用源选择与 RSI 验证')
    # 优先腾讯，其次东方财富；新浪复权未核实，不混入RSI。
    valid=[(h,s,d) for h,(s,d) in histories.items() if s!='新浪']
    valid.sort(key=lambda x:(-x[2].date.iloc[-1].timestamp(),x[1]!='腾讯'))
    if valid:
        h,s,d=valid[0];d=d.copy();st.success(f'选用 {s} / {h}，末日 {d.date.iloc[-1]:%Y-%m-%d}')
        cols=st.columns(3)
        for col,n in zip(cols,[12,27,135]):
            d[f'RSI{n}']=rsi(d.close.tolist(),n);col.metric(f'RSI{n}',f'{d[f"RSI{n}"].iloc[-1]:.2f}')
        st.line_chart(d.set_index('date')[['RSI12','RSI27','RSI135']].tail(120));st.line_chart(d.set_index('date').close.tail(120))
        st.caption('选择最新日期的合格日线，同日优先腾讯；尚未独立核验交易日及复权一致性。')
    else:st.error('没有合格的腾讯或东方财富前复权日线，停止RSI计算。')
    st.caption('报告仅保存在当前网页会话，关闭或云端重启可能丢失，请下载CSV。')
