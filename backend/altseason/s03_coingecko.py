"""Step 3: CoinGecko free API (current markets top-1000, category lists, 365d mcap history for top coins, /global snapshot)
(DefiLlama stablecoins: see 03b_fetch_stablecoins.py)."""
import requests, time, json, os, pandas as pd, numpy as np
from paths import D
CG=D+'coingecko/'; os.makedirs(CG,exist_ok=True)
S=requests.Session(); B='https://api.coingecko.com/api/v3'
def get(url,params=None):
    for k in range(6):
        r=S.get(url,params=params,timeout=60)
        if r.status_code==429: time.sleep(65); continue
        if r.status_code!=200: print('ERR',url,r.status_code,r.text[:200]); return None
        return r.json()
    return None
# current markets top 1000
if not os.path.exists(CG+'markets_now.parquet'):
    rows=[]
    for p in range(1,5):
        js=get(B+'/coins/markets',{'vs_currency':'usd','order':'market_cap_desc','per_page':250,'page':p}); rows+=js or []; time.sleep(8)
    m=pd.DataFrame(rows)[['id','symbol','name','market_cap','market_cap_rank','circulating_supply','total_supply','max_supply','current_price','total_volume']]
    m.to_parquet(CG+'markets_now.parquet',index=False)
# category membership for exclusions
cats={}
for c in ['stablecoins','wrapped-tokens','liquid-staking-tokens','tokenized-gold','bridged-tokens','liquid-restaking-tokens','fiat-backed-stablecoin','tokenized-exchange-traded-funds-etfs']:
    f=CG+f'cat_{c}.json'
    if os.path.exists(f): continue
    rows=[]
    for p in (1,2):
        js=get(B+'/coins/markets',{'vs_currency':'usd','category':c,'per_page':250,'page':p}); time.sleep(8)
        if not js: break
        rows+=[{'id':x['id'],'symbol':x['symbol']} for x in js]
        if len(js)<250: break
    json.dump(rows,open(f,'w'))
g=get(B+'/global'); json.dump(g,open(CG+'global_now.json','w')); time.sleep(8)
# 365d market chart for top coins (free tier: max 365 days history)
m=pd.read_parquet(CG+'markets_now.parquet')
for cid in m.sort_values('market_cap_rank').id.head(200):
    f=CG+f'mc365_{cid}.parquet'
    if os.path.exists(f): continue
    js=get(B+f'/coins/{cid}/market_chart',{'vs_currency':'usd','days':365,'interval':'daily'}); time.sleep(7)
    if not js: continue
    df=pd.DataFrame({'date':pd.to_datetime([x[0] for x in js['prices']],unit='ms').normalize(),
        'price':[x[1] for x in js['prices']],'mcap':[x[1] for x in js['market_caps']],'vol':[x[1] for x in js['total_volumes']]})
    df.drop_duplicates('date',keep='last').to_parquet(f,index=False)
print('done')
