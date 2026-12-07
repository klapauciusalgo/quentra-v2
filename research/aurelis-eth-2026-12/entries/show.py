import sys, pandas as pd; pd.set_option('display.width', 250); pd.set_option('display.max_rows', 400)
W = pd.read_csv(sys.argv[1], index_col=0)
c = ['ETH_trades','ETH_is_','ETH_oos2425','ETH_2026','ETH_total','ETH_dd_closed','ETH_dd_mtm','BTC_trades','BTC_is_','BTC_oos2425','BTC_2026','BTC_total','BTC_dd_closed','BTC_dd_mtm']
W = W[c].round(1); W.columns = [x.replace('ETH_', 'E_').replace('BTC_', 'B_').replace('dd_closed', 'ddc').replace('dd_mtm', 'ddm').replace('oos2425', '2425').replace('trades', 'n') for x in c]
if len(sys.argv) > 2: W = W[W.index.str.contains(sys.argv[2])]
print(W.to_string())
