import re, time, math, json
from datetime import datetime, date
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import pandas as pd
import streamlit as st

st.set_page_config(page_title='RSI135猎手 V3.2', layout='wide')
TZ=ZoneInfo('Asia/Shanghai')
SAMPLE='''000001 000002 000063 000066 000100 000157 000166 000333 000338 000400 000425 000538 000596 000625 000651 000661 000725 000768 000776 000783 000858 000895 000938 000977 000983 001979 002027 002050 002129 002142 002179 002230 002236 002241 002252 002271 002304 002311 002352 002371 002415 002459 002460 002475 002493 002594 002600 002601 002714 002736 600000 600009 600010 600015 600016 600018 600019 600028 600030 600031 600036 600050 600061 600085 600089 600104 600111 600150 600176 600183 600196 600276 600309 600406 600436 600438 600519 600570 600584 600585 600588 600660 600690 600760 600795 600809 600837 600887 600900 600905 600919 600926 601012 601088 601166 601318 601398 601600 601668 601899'''

def positive(x):
    x=float(x)
    if not math.isfinite(x) or x<=0: raise ValueError('无效价格')
    return x

def optional(a,i):
    try:
        v=float(a[i]);return v if math.isfinite(v) else None
    except (ValueError,IndexError):return None

def fetch(code, source, kind, timeout):
    headers={'User-Agent':'Mozilla/5.0','Referer':'https://finance.sina.com.cn/' if source=='新浪' else 'https://gu.qq.com/'}
    with requests.Session() as s:
        if source=='腾讯' and kind=='报价':
            r=s.get('https://qt.gtimg.cn/q='+code,headers=headers,timeout=timeout);r.raise_for_status(); a=r.content.decode('gb18030').split('~')
            if len(a)<31 or a[2]!=code[2:]: raise ValueError('报价代码不匹配')
            stamp=datetime.strptime(a[30],'%Y%m%d%H%M%S');return {'name':a[1],'price':positive(a[3]),'date':str(stamp.date()),'stamp':str(stamp),'cap':optional(a,45),'amount':optional(a,37),'pe':optional(a,39)}
        if source=='新浪' and kind=='报价':
            r=s.get('https://hq.sinajs.cn/list='+code,headers=headers,timeout=timeout);r.raise_for_status(); a=r.content.decode('gb18030').split('"')[1].split(',');stamp=a[30]+' '+a[31];datetime.fromisoformat(stamp)
            return {'name':a[0],'price':positive(a[3]),'date':a[30],'stamp':stamp}
        if source=='腾讯':
            r=s.get('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',params={'param':f'{code},day,,,500,qfq'},headers=headers,timeout=timeout);r.raise_for_status(); d=r.json()['data'][code]; a=d.get('qfqday') or d.get('day'); adj='qfq' if d.get('qfqday') else '未确认'; rows=[(x[0],x[2]) for x in a]; bars=[(x[0],float(x[1]),float(x[2]),float(x[3]),float(x[4]),float(x[5])) for x in a]
        else:
            r=s.get('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData',params={'symbol':code,'scale':240,'ma':'no','datalen':500},headers=headers,timeout=timeout);r.raise_for_status();a=r.json();rows=[(x['day'][:10],x['close']) for x in a];adj='未确认';bars=[]
        dates=[date.fromisoformat(x[0]) for x in rows]; closes=[positive(x[1]) for x in rows]
        if not dates or any(b<=a for a,b in zip(dates,dates[1:])): raise ValueError('K线日期重复或乱序')
        return {'date':str(dates[-1]),'count':len(rows),'closes':closes,'adj':adj,'bars':bars}

def rsi(values,n):
    if len(values)<=n:return None
    dif=[b-a for a,b in zip(values,values[1:])];g=sum(max(x,0) for x in dif[:n])/n;l=sum(max(-x,0) for x in dif[:n])/n
    for x in dif[n:]:g=(g*(n-1)+max(x,0))/n;l=(l*(n-1)+max(-x,0))/n
    return round(100*g/(g+l),3) if g+l else 50.0

import plotly.graph_objects as go
from plotly.subplots import make_subplots

def curve(c,n):
    out=[None]*n
    d=[b-a for a,b in zip(c,c[1:])]
    if len(d)<n:return [None]*len(c)
    g=sum(max(x,0) for x in d[:n])/n;l=sum(max(-x,0) for x in d[:n])/n
    out.append(100*g/(g+l) if g+l else 50.)
    for x in d[n:]:
        g=(g*(n-1)+max(x,0))/n;l=(l*(n-1)+max(-x,0))/n
        out.append(100*g/(g+l) if g+l else 50.)
    return out

def analyze(bars,ns):
    df=pd.DataFrame(bars,columns=['date','open','close','high','low','volume'])
    for i,n in enumerate(ns):df[f'R{i}']=curve(df.close.tolist(),n)
    for n in (20,50,120):df[f'MA{n}']=df.close.rolling(n).mean()
    a,b,z=df.iloc[-1][['R0','R1','R2']];p,q=df.iloc[-2][['R0','R1']]
    tags=[];lines=[]
    if p<=q and a>b:tags.append('金叉')
    if p>=q and a<b:tags.append('死叉')
    if a>b>z:tags.append('多头排列')
    if a<b<z:tags.append('空头排列')
    for col,kind in [('low','底背离'),('high','顶背离')]:
        v=df[col].tolist();fn=min if col=='low' else max
        piv=[i for i in range(max(2,len(v)-40),len(v)-2) if v[i]==fn(v[i-2:i+3]) and pd.notna(df.R0.iloc[i])]
        if len(piv)>=2:
            i,j=piv[-2:];r,t=df.R0.iloc[[i,j]]
            if j-i>=3 and j>=len(v)-8 and ((v[j]<v[i] and t>r+2) if col=='low' else (v[j]>v[i] and t<r-2)):
                tags.append(kind);lines.append((i,j,col))
    return df,tags,lines

@st.cache_data(ttl=120,show_spinner=False,max_entries=600)
def history(code,source,timeout):return fetch(code,source,'日线',timeout)

def scan(code,expected,ns,mode,cache):
    errors=[];start=time.monotonic()
    for source in (['腾讯','新浪'] if mode=='自动切换' else [mode]):
        for attempt in range(2):
            try:
                q=fetch(code,source,'报价',5);k=(history if cache else lambda c,s,t:fetch(c,s,'日线',t))(code,source,5)
                if q['date']!=expected or k['date']!=expected:raise ValueError('行情日期不符')
                if k['adj']!='qfq' or k['count']<max(500,max(ns)+2):raise ValueError('前复权或历史长度未达标')
                df,tags,lines=analyze(k['bars'],ns);last=df.iloc[-1]
                row={'代码':code[2:],'名称':q['name'],'价格':q['price'],'市值亿':q.get('cap'),'成交额亿':q.get('amount')/10000 if q.get('amount') is not None else None,'PE':q.get('pe'),'RSI短':round(last.R0,3),'RSI中':round(last.R1,3),'RSI长':round(last.R2,3),'形态':'、'.join(tags) or '无','MA120上方':bool(last.close>last.MA120),'MA120走平上行':bool(last.MA120>=df.MA120.iloc[-6]*0.999),'日期':expected,'来源':source,'耗时秒':round(time.monotonic()-start,2)}
                return row,k['bars'],None
            except Exception as e:errors.append(f'{source}: {e}');time.sleep(.5*(attempt+1))
    return None,None,' | '.join(errors)

st.title('RSI135猎手 V3.2')
st.caption('云端选股 · 日线前复权 · 技术形态仅供研究')
sample=SAMPLE.split();default=' '.join([x for pair in zip(sample[:50],sample[50:]) for x in pair])
raw=st.text_area('股票池（可粘贴同花顺代码）',default,height=120)
u=st.file_uploader('导入股票代码 TXT / CSV',type=['txt','csv'])
if u:
    try:raw=u.getvalue().decode('utf-8-sig')
    except UnicodeDecodeError:raw=u.getvalue().decode('gb18030',errors='replace')
codes=list(dict.fromkeys(('sh' if x.startswith('6') else 'sz')+x for x in re.findall(r'(?<!\d)(?:00[0-3]|30[01]|60[0135])\d{3}(?!\d)',raw)))
with st.expander('扫描设置',expanded=True):
    limit=st.selectbox('扫描上限',[10,30,50,100,200,500],index=2);workers=st.selectbox('并发',[1,3,5],index=1)
    expected=str(st.date_input('目标交易日（休市请手动调整）',datetime.now(TZ).date()));mode=st.selectbox('数据源',['自动切换','腾讯','新浪']);cache=st.checkbox('历史缓存（仅收盘后使用，120秒）',False)
    cols=st.columns(3);ns=tuple(int(c.number_input(label,2,250,n)) for c,label,n in zip(cols,['短RSI','中RSI','长RSI'],[12,27,135]))
codes=codes[:limit];st.caption(f'有效代码 {len(codes)} 只（仅格式校验）')
config=(tuple(codes),expected,ns,mode,cache)
if st.button('开始选股',type='primary',disabled=not codes):st.session_state.run={'config':config,'rows':{},'bars':{},'errors':{}};st.session_state.go=True
state=st.session_state.get('run')
if st.button('继续扫描 / 重试失败',disabled=not state or state['config']!=config):st.session_state.go=True
if state and st.session_state.pop('go',False):
    todo=[c for c in codes if c not in state['rows']];progress=st.progress(len(state['rows'])/len(codes));status=st.empty();done=len(state['rows'])
    with ThreadPoolExecutor(max_workers=workers) as pool:
        fs={pool.submit(scan,c,expected,ns,mode,cache):c for c in todo}
        for f in as_completed(fs):
            c=fs[f];row,bars,err=f.result();done+=1
            if row:state['rows'][c]=row;state['bars'][c]=bars;state['errors'].pop(c,None)
            else:state['errors'][c]=err
            progress.progress(done/len(codes));status.write(f'{done}/{len(codes)} · {c}')
if state:
    st.caption(f"结果交易日 {state['config'][1]} · RSI {state['config'][2]} · 成功 {len(state['rows'])} · 失败 {len(state['errors'])}")
    if state['errors']:
        with st.expander('失败明细'):st.dataframe(pd.DataFrame(list(state['errors'].items()),columns=['代码','原因']))
    if state['rows']:
        df=pd.DataFrame(state['rows'].values());view=df.copy()
        with st.expander('选股条件（无需重新联网）',expanded=True):
            basic=st.checkbox('启用价格≤50、市值≤300亿、非ST过滤',True);amount=st.number_input('当日成交额下限（亿，0不限）',0.,1000.,0.);trend=st.checkbox('MA120上方且近5日走平或上行');pe=st.checkbox('仅正PE（非严格盈利核验）');tags=st.multiselect('形态（任一满足）',['金叉','死叉','多头排列','空头排列','底背离','顶背离'])
            for col in ['RSI短','RSI中','RSI长']:
                lo,hi=st.slider(col,0,100,(0,100));view=view[view[col].between(lo,hi)]
        if basic:view=view[(view.价格<=50)&(pd.to_numeric(view.市值亿,errors='coerce')<=300)&~view.名称.str.contains('ST|退市|退$',case=False,regex=True)]
        if amount:view=view[pd.to_numeric(view.成交额亿,errors='coerce')>=amount]
        if trend:view=view[view.MA120上方 & view.MA120走平上行]
        if pe:view=view[pd.to_numeric(view.PE,errors='coerce')>0]
        if tags:view=view[view.形态.apply(lambda x:any(t in x for t in tags))]
        st.subheader(f'符合条件：{len(view)}只');st.dataframe(view,use_container_width=True,hide_index=True)
        st.download_button('导出选股结果',view.to_csv(index=False).encode('utf-8-sig'),'V32_selection.csv');st.download_button('导出全部有效数据',df.to_csv(index=False).encode('utf-8-sig'),'V32_all.csv')
        st.subheader('个股技术图表');choices=list(view.代码) or list(df.代码);code=st.selectbox('选择股票',choices,format_func=lambda x:x+' '+df.loc[df.代码==x,'名称'].iloc[0]);sym=('sh' if code.startswith('6') else 'sz')+code
        d,tags,lines=analyze(state['bars'][sym],state['config'][2]);n=st.selectbox('显示日线数量',[60,120,250,500],index=1);v=d.tail(n);fig=make_subplots(rows=2,cols=1,shared_xaxes=True,row_heights=[.6,.4],vertical_spacing=.04)
        fig.add_trace(go.Candlestick(x=v.date,open=v.open,high=v.high,low=v.low,close=v.close,increasing_line_color='red',decreasing_line_color='green',name='日K'),row=1,col=1)
        for m in (20,50,120):fig.add_trace(go.Scatter(x=v.date,y=v[f'MA{m}'],name=f'MA{m}'),row=1,col=1)
        for i,m in enumerate(state['config'][2]):fig.add_trace(go.Scatter(x=v.date,y=v[f'R{i}'],name=f'RSI{m}'),row=2,col=1)
        for i,j,col in lines:
            if i<v.index[0]:continue
            for r,field in [(1,col),(2,'R0')]:fig.add_trace(go.Scatter(x=d.date.iloc[[i,j]],y=d[field].iloc[[i,j]],mode='lines+markers',line=dict(dash='dash'),name='候选背离',showlegend=False),row=r,col=1)
        fig.update_layout(height=650,xaxis_rangeslider_visible=False,hovermode='x unified');fig.update_xaxes(type='category',nticks=6,showspikes=True,spikemode='across');fig.update_yaxes(range=[0,100],row=2,col=1);st.plotly_chart(fig,use_container_width=True)
st.info('新浪复权未核实，不能进入正式结果。续扫仅当前会话。成交额为当日而非日均；PE不能替代财报盈利核验。背离需右侧两根K线确认，未回测。')
