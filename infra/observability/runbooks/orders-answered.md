# orders-answered

Some home has not answered its order for ten seconds. Until it does, nobody knows whether it will react to a falling frequency, and the
power it owes is counted as neither ready nor missing. `./ballast trace` with the award shows how many orders were routed and how many
homes accepted one. Fewer accepted than routed: the way down is broken, so look at `./ballast logs gateway edge` for streams that ended.
Equal numbers: the answers do not come back, so look at the lag of the group `dispatch` in the health dashboard. Dispatch repeats an order
by itself and gives the home's share to another one when it stays silent, so do not send orders by hand; restarting gateway or dispatch is safe.
