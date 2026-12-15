from zipfile import ZipFile,ZIP_DEFLATED
from io import BytesIO
from pathlib import Path
def update(data,k,func):
 b=BytesIO()
 with ZipFile(BytesIO(data)) as z,ZipFile(b,'w',ZIP_DEFLATED) as out:
  for n in z.namelist():
   v=z.read(n)
   out.writestr(n,func(v) if n==k else v)
 return b.getvalue()
def sheet(v):
 return v.replace(b'<x:sheetData>',b'<x:cols><x:col min="1" max="2" width="28" customWidth="1"/></x:cols><x:sheetData>').replace(b'<x:row r="1">',b'<x:row r="1"><x:c r="A1" t="inlineStr"><x:is><x:t>Camera observation</x:t></x:is></x:c>').replace(b'</x:sheetData>',b'<x:row r="14"><x:c r="A14" t="inlineStr"><x:is><x:t>Source</x:t></x:is></x:c><x:c r="B14" t="inlineStr"><x:is><x:t>Group 04, mecanum-20261211-210516-366033.log, lines 3-13</x:t></x:is></x:c></x:row></x:sheetData>')
def book(v):
 return update(update(v,'xl/worksheets/sheet1.xml',sheet),'xl/styles.xml',lambda b:b.replace(b'<x:font />',b'<x:font><x:name val="Aptos"/><x:sz val="11"/></x:font>'))
f=Path('candidate.pptx')
f.write_bytes(update(f.read_bytes(),'ppt/slides/charts/embeddings/package.xlsx',book))
