"""Step 1: build the Binance symbol universe (live + BREAK from exchangeInfo, + purged/delisted from data.binance.vision listing)."""
import requests, re, json, time, pandas as pd
import os
from paths import D as OUT
os.makedirs(OUT, exist_ok=True)
ei=requests.get("https://api.binance.com/api/v3/exchangeInfo",timeout=120).json()
rows=[{'symbol':s['symbol'],'base':s['baseAsset'],'quote':s['quoteAsset'],'status':s['status'],'src':'exchangeInfo'} for s in ei['symbols']]
ei_df=pd.DataFrame(rows)
# data.binance.vision listing (includes pairs that were delisted and purged from exchangeInfo)
vis=[]; marker=''
while True:
    r=requests.get("https://s3-ap-northeast-1.amazonaws.com/data.binance.vision",params={'prefix':'data/spot/monthly/klines/','delimiter':'/','marker':marker},timeout=120).text
    vis+=re.findall(r'<Prefix>data/spot/monthly/klines/([A-Z0-9]+)/</Prefix>',r)
    m=re.search(r'<NextMarker>(.*?)</NextMarker>',r)
    if not m or '<IsTruncated>true' not in r: break
    marker=m.group(1); time.sleep(0.3)
vis=set(vis)
ei_df['in_vision']=ei_df.symbol.isin(vis)
extra=sorted(vis-set(ei_df.symbol))
ex=[]
for s in extra:
    for q in ('USDT','BTC'):
        if s.endswith(q) and len(s)>len(q):
            ex.append({'symbol':s,'base':s[:-len(q)],'quote':q,'status':'PURGED','src':'vision','in_vision':True})
df=pd.concat([ei_df,pd.DataFrame(ex)],ignore_index=True)
df=df[df.quote.isin(['USDT','BTC'])]
df.to_csv(OUT+'binance_symbols_raw.csv',index=False)
print(df.groupby(['quote','status']).size())
