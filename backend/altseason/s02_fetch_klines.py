"""Step 2: download daily klines (USDT + BTC quote, live/BREAK/purged) from Binance public REST,
fallback to data.binance.vision monthly zips for purged pairs. Resumable: skips symbols already in raw dir."""
import requests, time, io, zipfile, os, sys, numpy as np, pandas as pd
from paths import D
RAW=D+'raw_klines/'; os.makedirs(RAW,exist_ok=True)
syms=pd.read_csv(D+'binance_symbols_raw.csv')
lev=syms.base.str.contains(r'(UP|DOWN|BULL|BEAR)$') & (syms.base.str.len()>4)
syms=syms[~lev]
START=int(pd.Timestamp('2017-07-01',tz='UTC').timestamp()*1000)
COLS=['open_time','open','high','low','close','volume','close_time','quote_volume','trades','tb_base','tb_quote','ign']
S=requests.Session()
def rest(sym):
    out=[]; st=START
    while True:
        for k in range(5):
            try:
                r=S.get('https://api.binance.com/api/v3/klines',params={'symbol':sym,'interval':'1d','startTime':st,'limit':1000},timeout=30)
                if r.status_code==429 or r.status_code==418: time.sleep(60); continue
                if r.status_code==400: return out
                r.raise_for_status(); break
            except Exception as e:
                time.sleep(5)
        else: return out
        js=r.json()
        if not js: break
        out+=js
        if len(js)<1000: break
        st=js[-1][0]+86400000; time.sleep(0.15)
    return out
def vision(sym):
    out=[]
    for m in pd.period_range('2017-07',pd.Timestamp.now(tz='UTC').tz_localize(None),freq='M'):
        u=f'https://data.binance.vision/data/spot/monthly/klines/{sym}/1d/{sym}-1d-{m}.zip'
        r=S.get(u,timeout=30)
        if r.status_code!=200: continue
        z=zipfile.ZipFile(io.BytesIO(r.content))
        df=pd.read_csv(z.open(z.namelist()[0]),header=None)
        out+=df.values.tolist()
    return out
done=0
for _,row in syms.iterrows():
    f=RAW+row.symbol+'.parquet'
    if os.path.exists(f) or os.path.exists(f+'.empty'): continue
    data=rest(row.symbol) if row.status!='PURGED' else []
    if not data and row.in_vision: data=vision(row.symbol)
    if not data:
        open(f+'.empty','w').close(); continue
    df=pd.DataFrame(data,columns=COLS[:len(data[0])])
    ot=pd.to_numeric(df.open_time)
    ot=np.where(ot>1e14,ot//1000,ot)  # vision files from 2025 use microseconds
    out=pd.DataFrame({'date':pd.to_datetime(ot,unit='ms').normalize()})
    for c in ['open','high','low','close','volume','quote_volume']: out[c]=pd.to_numeric(df[c]).astype('float64')
    out['trades']=pd.to_numeric(df['trades']).astype('int32')
    out=out.drop_duplicates('date').sort_values('date')
    out.to_parquet(f,index=False)
    done+=1
    if done%50==0: print(done,row.symbol,flush=True)
print('finished',done)
