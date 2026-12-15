"""Step 3b: DefiLlama stablecoin circulating supply history (free, full history since 2017-11): total, USDT, USDC."""
import requests, numpy as np, pandas as pd
from paths import D
L='https://stablecoins.llama.fi'; S=requests.Session()
def ser(js,name):
    return pd.DataFrame({'date':pd.to_datetime([int(x['date']) for x in js],unit='s').normalize(),
                         name:[x.get('totalCirculatingUSD',{}).get('peggedUSD',np.nan) for x in js]}).drop_duplicates('date',keep='last')
st=ser(S.get(L+'/stablecoincharts/all',timeout=120).json(),'stable_total')
for sid,name in [(1,'usdt'),(2,'usdc')]:
    st=st.merge(ser(S.get(L+'/stablecoincharts/all',params={'stablecoin':sid},timeout=120).json(),name),on='date',how='left')
st.to_parquet(D+'stablecoins_defillama.parquet',index=False)
print(st.iloc[[0,30,365,1000,-1]])
