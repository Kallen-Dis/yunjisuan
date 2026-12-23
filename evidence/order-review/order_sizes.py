"""Extract anonymous order-size percentiles from UCI Online Retail (CC BY 4.0)."""
from collections import Counter
import hashlib,io,json,sys,zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

def quantities(source):
    with zipfile.ZipFile(source) as z:
        data = z.read("Online Retail.xlsx")
    orders = Counter()
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        strings = ["".join(t.text or "" for t in elem.iter(namespace+"t"))
                   for elem in ET.fromstring(book.read("xl/sharedStrings.xml"))]
        def field(c):
            val = c.findtext(namespace+"v")
            return strings[int(val)] if c.get("t")=="s" else val
        count = valid = 0
        with book.open("xl/worksheets/sheet1.xml") as sheet:
            for _, row in ET.iterparse(sheet):
                if row.tag!=namespace+"row":
                    continue
                cells = {c.get("r")[0]:field(c) for c in row if c.get("r")[0] in "ADF"}
                row.clear()
                if count==0:
                    assert cells=={"A":"InvoiceNo","D":"Quantity","F":"UnitPrice"}, cells
                else:
                    invoice = cells["A"]
                    q = int(cells["D"])
                    if invoice.isdecimal() and q>0 and float(cells["F"])>0:
                        orders[invoice] += q
                        valid += 1
                count += 1
    ordered = sorted(orders.values())
    return dict(sha256=hashlib.sha256(data).hexdigest(),rows=count-1,valid=valid,
                invoices=len(orders),sizes=[ordered[(2*i+1)*len(ordered)//200] for i in range(100)])

if __name__=="__main__":
    print(json.dumps(quantities(Path(sys.argv[1])),indent=2))
