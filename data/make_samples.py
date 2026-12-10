"""SYNTHETIC sample data (not the official starter kit)."""
import json, fitz
C = {"SUP-A":("0.5% of the order value per day","2","10","flood, earthquake, pandemic"),
     "SUP-B":("1% of the order value per day","1","15","strike, cyclone, port closure"),
     "SUP-C":("INR 25,000 per day","3","20","earthquake, fire")}
for s,(rate,g,cap,fm) in C.items():
    d = fitz.open(); p = d.new_page()
    p.insert_textbox((50,50,550,750), f"Master Service Agreement {s}\n\n4.2 Late Delivery Penalty\nThe Supplier shall pay {rate} after a grace period of {g} days, capped at {cap}% of the order value.\n\n9.1 Force Majeure\nNo penalty applies for delay caused by {fm}.\n")
    d.save(f"data/contracts/{s}.pdf")
po = lambda i,s,n,pr,q,v:{"po_id":i,"supplier_id":s,"supplier_name":n,"product":pr,"quantity":q,"expected_delivery_date":"2026-12-25","order_value":v}
json.dump({"as_of_date":"2026-12-10","currency":"INR","purchase_orders":[
    po("PO-1001","SUP-A","Apex Components","controller board",500,2000000),
    po("PO-1002","SUP-B","Bharat Metals","steel bracket",1000,400000),
    po("PO-1003","SUP-C","Coastal Polymers","polymer housing",800,1200000)]}, open("data/orders.json","w"), indent=1)
v = lambda s,p,q,u,l:{"supplier_id":s,"product":p,"available":q,"unit_price":u,"lead_days":l}
json.dump([v("V-1","controller board",600,4200,7), v("V-2","controller board",900,3900,30),
    v("V-3","steel bracket",700,420,5), v("V-4","steel bracket",600,450,6),
    v("V-5","polymer housing",1000,1600,8)], open("data/vendors.json","w"), indent=1)
