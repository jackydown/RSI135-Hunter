import re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np
import pandas as pd
import requests
import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots

st.set_page_config(page_title='RSI135猎手 · 缅A山河图',layout='wide')
st.markdown('''<style>.stApp{background:#101917;color:#e2d1a7} h1,h2,h3{color:#d9bf85}</style>''',unsafe_allow_html=True)
st.title('RSI135猎手 V3.4 · 缅A山河图 · 历史回测版')
st.caption('不争一日涨跌，只取一段山河｜中期波段区间研究')

def symbol(code):
    return ('sh' if code.startswith('6') else 'sz' if code.startswith(('0','3')) else 'bj')+code

@st.cache_data(ttl=1800,show_spinner=False)
def history(code):
    sym=symbol(code); last=''
    for host in ['https://web.ifzq.gtimg.cn','https://web.sqt.gtimg.cn']:
        for attempt in range(2):
            try:
                r=requests.get(host+'/appstock/app/fqkline/get',params={'param':f'{sym},day,,,1800,qfq'},timeout=12,headers={'User-Agent':'Mozilla/5.0'})
                r.raise_for_status(); obj=r.json()['data'][sym]; rows=obj.get('qfqday')
                if not rows: raise ValueError('无前复权日线')
                df=pd.DataFrame([x[:6] for x in rows],columns=['日期','开','收','高','低','量'])
                df['日期']=pd.to_datetime(df['日期']); df=df.set_index('日期').sort_index(); df=df[~df.index.duplicated(keep='last')].astype(float)
                if len(df)<150 or (df['收']<=0).any(): raise ValueError('历史数据不足或价格异常')
                qt=obj.get('qt',{}).get(sym,[]); name=qt[1] if len(qt)>1 else code
                return df,name
            except Exception as e: last=str(e); time.sleep(.4)
    raise RuntimeError(last)

def rsi(s,n):
    d=s.diff(); a=d.clip(lower=0).ewm(alpha=1/n,adjust=False,min_periods=n).mean(); b=(-d).clip(lower=0).ewm(alpha=1/n,adjust=False,min_periods=n).mean()
    return (100*a/(a+b)).mask((a+b)==0,50)

def indicators(df,periods,window,lo,hi):
    d=df.copy(); a,b,c=periods
    for k,n in zip(['短','中','长'],periods):
        d[k]=rsi(d['收'],n)
        d[k+'百分位']=d[k].rolling(window,min_periods=window).apply(lambda x:100*np.mean(x<=x[-1]),raw=True)
    d['MA120']=d['收'].rolling(120).mean(); d['MA250']=d['收'].rolling(250).mean()
    p=d['长百分位']; m=d['中百分位']; s=d['短']; repair=(d['中']>d['中'].shift(5)) & (s>s.shift(3)); weaken=(d['中']<d['中'].shift(5)) & (s<s.shift(3))
    low=(p<=lo)&(m<=min(lo+20,50)); high=(p>=hi)&(m>=max(hi-20,50))
    d['区域']=np.select([low&repair,low,high&weaken,high,(d['长']<50)&(d['长']<d['长'].shift(10)),d['长']>50],['山谷回春','幽谷寻踪','峰顶转弱','峰顶警戒','悬崖预警','顺势登山'],default='中位观察')
    d.loc[p.isna()|m.isna(),'区域']='历史不足'
    d['低位']=low; d['高位']=high
    d['区间天数']=d.groupby((d['区域']!=d['区域'].shift()).cumsum()).cumcount()+1
    return d

def backtest(d,side,hold,delay,fee):
    flag=d['低位' if side=='低位' else '高位']
    starts=np.flatnonzero((flag & ~flag.shift(1,fill_value=False)).to_numpy())
    out=[]; last=-1
    for i in starts:
        j=i+1+delay; k=j+hold-1
        if j<=last or k>=len(d): continue
        entry=d['开'].iloc[j]; end=d['收'].iloc[k]
        if not np.isfinite(entry) or entry<=0: continue
        path=d.iloc[j:k+1]
        if not np.isfinite(path[['开','收','高','低']].to_numpy()).all(): continue
        out.append({'信号日期':d.index[i],'执行日期':d.index[j],'结束日期':d.index[k],
                    '区域':d['区域'].iloc[i],'持有日':hold,'延迟日':delay,
                    '收益%':100*(end/entry-1-fee),'最大不利变动%':100*min(0,path['低'].min()/entry-1),
                    '最大有利变动%':100*max(0,path['高'].max()/entry-1)})
        last=k
    return pd.DataFrame(out,columns=['信号日期','执行日期','结束日期','区域','持有日','延迟日','收益%','最大不利变动%','最大有利变动%'])

def summarize(t,side):
    rows=[]
    for (h,delay),g in t.groupby(['持有日','延迟日']):
        r=g['收益%']; adverse=g['最大不利变动%']
        rows.append({'持有日':h,'延迟日':delay,'独立样本':len(g),'股票数':g['代码'].nunique(),
                     '平均收益%':r.mean(),'中位收益%':r.median(),'正收益比例%':100*(r>0).mean(),
                     '负收益比例%':100*(r<0).mean(),'平均最大不利%':adverse.mean(),
                     '最差不利%':adverse.min(),'平均最大有利%':g['最大有利变动%'].mean()})
    return pd.DataFrame(rows)

def chart(d):
    d=d.tail(350); f=make_subplots(rows=2,cols=1,shared_xaxes=True,row_heights=[.58,.42],vertical_spacing=.04)
    f.add_trace(go.Candlestick(x=d.index,open=d['开'],high=d['高'],low=d['低'],close=d['收'],increasing_line_color='#ef5350',decreasing_line_color='#26a69a',name='日K'),row=1,col=1)
    for k in ['MA120','MA250']: f.add_trace(go.Scatter(x=d.index,y=d[k],name=k),row=1,col=1)
    for k,col in zip(['短','中','长'],['#54a7ed','#e8b44c','#b88af0']): f.add_trace(go.Scatter(x=d.index,y=d[k],name='RSI'+k,line=dict(color=col)),row=2,col=1)
    for flag,color in [('低位','#21865b'),('高位','#a94242')]:
        mask=d[flag]; groups=(mask!=mask.shift()).cumsum()
        for _,g in d[mask].groupby(groups[mask]): f.add_vrect(x0=g.index[0],x1=g.index[-1]+pd.Timedelta(days=1),fillcolor=color,opacity=.15,line_width=0,row=2,col=1)
    f.update_layout(template='plotly_dark',height=620,xaxis_rangeslider_visible=False,margin=dict(l=10,r=10,t=20,b=10)); f.update_yaxes(range=[0,100],row=2,col=1)
    return f

with st.sidebar:
    st.header('猎手参数')
    a=st.number_input('短周期',2,250,12); b=st.number_input('中周期',2,250,27); c=st.number_input('长周期',2,300,135)
    window=st.selectbox('历史百分位窗口（交易日）',[252,504,756],index=1)
    lo=st.slider('低位百分位',5,35,20); hi=st.slider('高位百分位',65,95,80)
    workers=st.slider('并发请求数',1,6,3); exclude=st.checkbox('排除科创板',True)
    maxprice=st.number_input('最高股价（0不限）',0.,1000.,0.)
    st.caption('百分位为相对历史位置，不等于绝对RSI。')
if not a<b<c: st.error('周期必须短 < 中 < 长'); st.stop()
params=((a,b,c),window,lo,hi)
upload=st.file_uploader('导入股票池 CSV（支持V3.2导出文件）',type=['csv'])
raw=st.text_area('股票代码（空格、逗号或换行分隔）','000001 600000 000063 600031 000002 000066 000100 000157 000166 000333 000338 000400 000425 000538 000596 000625 000651 000661 000725 000768 000776 000783 000858 000895 000938 000977 000983 001979 002027 002050 002129 002142 002179 002230 002236 002241 002252 002271 002304 002311 002352 002371 002415 002459 002460 002475 002493 002594 002600 002601')
if upload:
    try:
        pool=pd.read_csv(upload,dtype=str); col=next((x for x in ['代码','股票代码','code'] if x in pool),pool.columns[0]); raw=' '.join(pool[col].dropna().str.zfill(6))
    except Exception as e: st.error(str(e)); st.stop()
codes=list(dict.fromkeys(re.findall(r'(?<!\d)\d{6}(?!\d)',raw))); codes=[x for x in codes if x.startswith(('0','3','6','4','8','9')) and not(exclude and x.startswith('68'))]
limit=st.selectbox('扫描上限',[10,30,50,100,200],index=2)
codes=codes[:limit]
if 'data' not in st.session_state: st.session_state.data={}; st.session_state.errors={}
if st.button('开始扫描山河',type='primary'):
    st.session_state.data={}; st.session_state.errors={}
    st.session_state.pop('bt34',None)
    if not codes: st.warning('请输入有效六位代码')
    else:
        progress=st.progress(0); status=st.empty()
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures={ex.submit(history,x):x for x in codes}
            for i,f in enumerate(as_completed(futures)):
                x=futures[f]
                try: st.session_state.data[x]=f.result()
                except Exception as e: st.session_state.errors[x]=str(e)
                progress.progress((i+1)/len(codes)); status.write(f'{i+1}/{len(codes)} · {x}')
if st.session_state.errors:
    with st.expander('失败记录'):
        st.write(st.session_state.errors)
    if st.button('重试失败股票'):
        for x in list(st.session_state.errors):
            try: st.session_state.data[x]=history(x); del st.session_state.errors[x]
            except Exception as e: st.session_state.errors[x]=str(e)
        st.rerun()
results=[]; details={}
for code,(df,name) in st.session_state.data.items():
    d=indicators(df,*params); z=d.iloc[-1]
    if maxprice and z['收']>maxprice: continue
    details[code]=d
    results.append({'代码':code,'名称':name,'价格':z['收'],'区域':z['区域'],'持续天数':z['区间天数'],'RSI短':z['短'],'RSI中':z['中'],'RSI长':z['长'],'长线百分位':z['长百分位'],'中线百分位':z['中百分位'],'日期':str(d.index[-1].date()),'历史根数':len(d)})
if results:
    table=pd.DataFrame(results); st.subheader('山河全景'); st.caption('仅统计本次导入股票池；请核对行情日期，未收盘日线可能变化。')
    st.bar_chart(table['区域'].value_counts()); zones=st.multiselect('区域筛选',table['区域'].unique(),default=list(table['区域'].unique())); view=table[table['区域'].isin(zones)].sort_values('长线百分位'); st.dataframe(view,hide_index=True); st.download_button('导出扫描结果',view.to_csv(index=False).encode('utf-8-sig'),'V34_山河图.csv')
    code=st.selectbox('个股研究',list(details),format_func=lambda x:x+' '+st.session_state.data[x][1]); d=details[code]; st.plotly_chart(chart(d),use_container_width=True)
    st.subheader('周线趋势（含可能未完成的本周）'); w=d[['开','收','高','低','量']].resample('W-FRI').agg({'开':'first','收':'last','高':'max','低':'min','量':'sum'}).dropna(); st.line_chart(pd.DataFrame({f'RSI{n}':rsi(w['收'],n) for n in (a,b,c)}).tail(100))
    st.subheader('历史区域回放')
    replay=d[['收','区域','区间天数','短','中','长','长百分位','中百分位']].copy()
    changes=replay[replay['区域'].ne(replay['区域'].shift())].copy()
    changes['前一区域']=replay['区域'].shift().reindex(changes.index)
    st.dataframe(changes.sort_index(ascending=False))
    st.download_button('导出区域转换记录',changes.to_csv().encode('utf-8-sig'),f'V34_{code}_区域转换.csv')
    st.subheader('古道寻迹 · 批量历史回测')
    st.caption('回测使用已下载的全部股票，不受当前价格或区域筛选影响。信号日收盘确认，下一交易日开盘为基准。')
    side=st.radio('研究区间',['低位','高位'],horizontal=True)
    fee=st.number_input('往返交易成本（%）',0.,5.,.2)/100
    holds=st.multiselect('持有交易日',[5,10,20,40,60],default=[5,10,20,60])
    delays=st.multiselect('延迟交易日',[0,3,5,10],default=[0,3,5,10])
    if st.button('开始批量回测'):
        all_events=[]; coverage=[]
        for x,(bars,name) in st.session_state.data.items():
            hist=indicators(bars,*params)
            valid=hist[hist['区域']!='历史不足']
            coverage.append({'代码':x,'名称':name,'历史根数':len(hist),'有效区域日数':len(valid),'起始日期':str(hist.index[0].date()),'结束日期':str(hist.index[-1].date())})
            for h in holds:
                for delay in delays:
                    t=backtest(hist,side,h,delay,fee if side=='低位' else 0)
                    if not t.empty: all_events.append(t.assign(代码=x,名称=name))
        events=pd.concat(all_events,ignore_index=True) if all_events else pd.DataFrame()
        st.session_state['bt34']=(events,pd.DataFrame(coverage),side,params,fee,holds,delays)
    if 'bt34' in st.session_state:
        events,coverage,oldside,oldparams,oldfee,oldholds,olddelays=st.session_state['bt34']
        st.caption(f'上次回测：{oldside}；参数 {oldparams}；成本 {oldfee*100:.2f}%（高位不扣费）；持有 {oldholds}；延迟 {olddelays}')
        st.dataframe(coverage,hide_index=True)
        st.download_button('导出数据覆盖报告',coverage.to_csv(index=False).encode('utf-8-sig'),'V34_覆盖.csv')
        if events.empty: st.warning('没有完整历史事件，请检查历史长度或调整窗口。')
        else:
            summary=summarize(events,oldside)
            st.dataframe(summary,hide_index=True)
            st.line_chart(summary.pivot(index='持有日',columns='延迟日',values='平均收益%'))
            st.download_button('导出回测统计',summary.to_csv(index=False).encode('utf-8-sig'),'V34_回测统计.csv')
            st.dataframe(events,hide_index=True)
            st.download_button('导出全部事件',events.to_csv(index=False).encode('utf-8-sig'),'V34_回测事件.csv')
    st.caption('高位统计是后续持有毛收益，负收益比例可用于观察风险提示；不是卖出策略盈利。每只股票每组参数不重复持仓，跨股票及参数仍可能相关。未模拟涨跌停、停牌成交、滑点、分红现金流；当前股票池存在幸存者偏差。')
else: st.info('导入股票池后开始扫描。')
st.caption('研究工具，不构成交易指令。历史表现不保证未来收益。')
