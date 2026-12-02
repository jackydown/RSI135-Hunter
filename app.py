import re, time, math, json
from datetime import datetime, date
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import pandas as pd
import streamlit as st

st.set_page_config(page_title='RSI135猎手 V3.1', layout='wide')
TZ=ZoneInfo('Asia/Shanghai')
SAMPLE='''000001 000002 000063 000066 000100 000157 000166 000333 000338 000400 000425 000538 000596 000625 000651 000661 000725 000768 000776 000783 000858 000895 000938 000977 000983 001979 002027 002050 002129 002142 002179 002230 002236 002241 002252 002271 002304 002311 002352 002371 002415 002459 002460 002475 002493 002594 002600 002601 002714 002736 600000 600009 600010 600015 600016 600018 600019 600028 600030 600031 600036 600050 600061 600085 600089 600104 600111 600150 600176 600183 600196 600276 600309 600406 600436 600438 600519 600570 600584 600585 600588 600660 600690 600760 600795 600809 600837 600887 600900 600905 600919 600926 601012 601088 601166 601318 601398 601600 601668 601899'''

def positive(x):
    x=float(x)
    if not math.isfinite(x) or x<=0: raise ValueError('无效价格')
    return x

def fetch(code, source, kind, timeout):
    headers={'User-Agent':'Mozilla/5.0','Referer':'https://finance.sina.com.cn/' if source=='新浪' else 'https://gu.qq.com/'}
    with requests.Session() as s:
        if source=='腾讯' and kind=='报价':
            r=s.get('https://qt.gtimg.cn/q='+code,headers=headers,timeout=timeout);r.raise_for_status(); a=r.content.decode('gb18030').split('~')
            if len(a)<31 or a[2]!=code[2:]: raise ValueError('报价代码不匹配')
            stamp=datetime.strptime(a[30],'%Y%m%d%H%M%S');return {'name':a[1],'price':positive(a[3]),'date':str(stamp.date()),'stamp':str(stamp)}
        if source=='新浪' and kind=='报价':
            r=s.get('https://hq.sinajs.cn/list='+code,headers=headers,timeout=timeout);r.raise_for_status(); a=r.content.decode('gb18030').split('"')[1].split(',');stamp=a[30]+' '+a[31];datetime.fromisoformat(stamp)
            return {'name':a[0],'price':positive(a[3]),'date':a[30],'stamp':stamp}
        if source=='腾讯':
            r=s.get('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',params={'param':f'{code},day,,,500,qfq'},headers=headers,timeout=timeout);r.raise_for_status(); d=r.json()['data'][code]; a=d.get('qfqday') or d.get('day'); adj='qfq' if d.get('qfqday') else '未确认'; rows=[(x[0],x[2]) for x in a]
        else:
            r=s.get('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData',params={'symbol':code,'scale':240,'ma':'no','datalen':500},headers=headers,timeout=timeout);r.raise_for_status();a=r.json();rows=[(x['day'][:10],x['close']) for x in a];adj='未确认'
        dates=[date.fromisoformat(x[0]) for x in rows]; closes=[positive(x[1]) for x in rows]
        if not dates or any(b<=a for a,b in zip(dates,dates[1:])): raise ValueError('K线日期重复或乱序')
        return {'date':str(dates[-1]),'count':len(rows),'closes':closes,'adj':adj}

def rsi(values,n):
    if len(values)<=n:return None
    dif=[b-a for a,b in zip(values,values[1:])];g=sum(max(x,0) for x in dif[:n])/n;l=sum(max(-x,0) for x in dif[:n])/n
    for x in dif[n:]:g=(g*(n-1)+max(x,0))/n;l=(l*(n-1)+max(-x,0))/n
    return round(100*g/(g+l),3) if g+l else 50.0

def task(code, workers, rnd, mode, retries, timeout, expected):
    start=time.monotonic(); logs=[]; result={}; sources={}
    for kind in ['报价','日线']:
        for source in (['腾讯','新浪'] if mode=='自动切换' else [mode]):
            for j in range(retries+1):
                t=time.monotonic()
                try:
                    d=fetch(code,source,kind,timeout);logs.append({'代码':code,'线程':workers,'轮次':rnd,'类型':kind,'来源':source,'尝试':j+1,'成功':True,'耗时秒':round(time.monotonic()-t,3),'详情':str({k:v for k,v in d.items() if k!='closes'})});result[kind]=d;sources[kind]=source;break
                except Exception as e:
                    logs.append({'代码':code,'线程':workers,'轮次':rnd,'类型':kind,'来源':source,'尝试':j+1,'成功':False,'耗时秒':round(time.monotonic()-t,3),'详情':str(e)[:350]});time.sleep(0.5*(j+1))
            if kind in result:break
        time.sleep(0.2)
    q=result.get('报价',{});k=result.get('日线',{});both=bool(q and k);fresh=both and q['date']==k['date']==expected;adj=k.get('adj','');enough=k.get('count',0)>=500;usable=bool(fresh and adj=='qfq' and enough and sources.get('报价')==sources.get('日线'))
    row={'代码':code,'名称':q.get('name',''),'线程':workers,'轮次':rnd,'连接成功':both,'日期一致且符合目标':fresh,'达到500根':enough,'严格可用':usable,'报价来源':sources.get('报价',''),'日线来源':sources.get('日线',''),'价格':q.get('price'),'报价时间':q.get('stamp',''),'日线日期':k.get('date',''),'K线数':k.get('count',0),'复权':adj,'耗时秒':round(time.monotonic()-start,3),'请求次数':len(logs),'失败原因':' | '.join(x['详情'] for x in logs if not x['成功'])}
    for n in [12,27,135]:row[f'RSI{n}']=rsi(k['closes'],n) if usable else None
    return row,logs

st.title('RSI135猎手 V3.1')
st.caption('云端批量压力测试 · 不提供买卖信号 · 不使用行情缓存')
raw=st.text_area('测试股票代码（内置100只样本，可替换）',SAMPLE,height=130)
codes=list(dict.fromkeys(('sh' if x.startswith('6') else 'sz')+x for x in re.findall(r'(?<!\d)(?:00[0-3]|30[01]|60[0135])\d{3}(?!\d)',raw)))
n=st.selectbox('股票数量',[10,30,50,100],index=0);workers=st.multiselect('并发线程',[1,3,5],default=[1]);rounds=st.selectbox('重复轮次',[1,2,3]);mode=st.radio('数据源',['自动切换','腾讯','新浪'],horizontal=True);expected=str(st.date_input('目标交易日期（节假日请手动改为最近交易日）',datetime.now(TZ).date()));retries=st.selectbox('每接口额外重试',[0,1,2],index=1);timeout=st.selectbox('连接/读取超时（秒）',[5,8,12],index=0)
config=(tuple(codes[:n]),tuple(workers),rounds,mode,expected,retries,timeout)
if st.button('开始新测试',type='primary',disabled=not codes or not workers):st.session_state['run']={'config':config,'rows':[],'logs':[]};st.session_state['go']=True
state=st.session_state.get('run');resume=st.button('继续未完成测试',disabled=not state or state['config']!=config)
if resume:st.session_state['go']=True
if state and st.session_state.pop('go',False):
    jobs=[(c,w,r) for w in workers for r in range(1,rounds+1) for c in codes[:n]];done={(x['代码'],x['线程'],x['轮次']) for x in state['rows']};p=st.progress(len(done)/len(jobs));status=st.empty()
    for w in workers:
        for rnd in range(1,rounds+1):
            todo=[c for c in codes[:n] if (c,w,rnd) not in done]
            with ThreadPoolExecutor(max_workers=w) as pool:
                futures=[pool.submit(task,c,w,rnd,mode,retries,timeout,expected) for c in todo]
                for f in as_completed(futures):
                    row,logs=f.result();state['rows'].append(row);state['logs'].extend(logs);p.progress(len(state['rows'])/len(jobs));status.write(f"{len(state['rows'])}/{len(jobs)} · {row['代码']} · {w}线程")
    st.success('本轮测试结束')
if state and state['rows']:
    df=pd.DataFrame(state['rows']); logs=pd.DataFrame(state['logs']);st.caption('下方为最近一次测试结果；修改参数不会改变旧报告。');a,b,c=st.columns(3);a.metric('已测股票任务',len(df));b.metric('连接成功率',f"{df['连接成功'].mean():.1%}");c.metric('严格可用率',f"{df['严格可用'].mean():.1%}")
    summary=df.groupby('线程').agg(任务数=('代码','size'),连接成功率=('连接成功','mean'),严格可用率=('严格可用','mean'),平均任务秒=('耗时秒','mean'),P95任务秒=('耗时秒',lambda x:x.quantile(.95))).reset_index();st.dataframe(summary,use_container_width=True);st.dataframe(logs.groupby(['线程','来源','类型']).agg(请求次数=('成功','size'),请求成功率=('成功','mean'),平均请求秒=('耗时秒','mean')).reset_index(),use_container_width=True);st.dataframe(df,use_container_width=True)
    for label,frame,name in [('下载股票测试报告',df,'stocks'),('下载逐次请求日志',logs,'requests'),('下载并发汇总',summary,'summary')]:st.download_button(label,frame.to_csv(index=False).encode('utf-8-sig'),f'V31_{name}.csv','text/csv')
    with st.expander('失败及请求明细'):st.dataframe(logs,use_container_width=True)
st.info('严格可用：两个接口均成功、日期等于目标交易日、至少500根、腾讯返回前复权字段且两个接口同源。新浪复权未核实，不计算正式RSI。续测仅限当前会话，服务器重启会丢失进度。')
