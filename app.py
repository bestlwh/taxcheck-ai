from pathlib import Path
import io,json,pandas as pd
from fastapi import FastAPI,UploadFile,File,Form,HTTPException
from fastapi.responses import FileResponse,StreamingResponse
from engine import analyze, COLS
ROOT=Path(__file__).parent
app=FastAPI(title='TaxCheck AI v1.2')
@app.get('/')
def home():return FileResponse(ROOT/'index.html')
@app.get('/api/metrics')
def metrics():return json.loads((ROOT/'models/metrics.json').read_text())
@app.get('/api/demo')
def demo():return analyze(pd.read_csv(ROOT/'data/history.csv'),pd.read_csv(ROOT/'data/current.csv'),'2025-12')
@app.get('/api/sample/{kind}')
def sample(kind:str):
 if kind not in ('history','current'):raise HTTPException(404)
 return FileResponse(ROOT/'data'/f'{kind}.csv',filename=f'{kind}_sample.csv')
async def read(file):
 data=await file.read(15*1024*1024+1)
 if len(data)>15*1024*1024:raise ValueError('파일당 최대 15MB')
 if file.filename.lower().endswith('.xlsx'):return pd.read_excel(io.BytesIO(data))
 if file.filename.lower().endswith('.csv'):
  try:return pd.read_csv(io.BytesIO(data),encoding='utf-8-sig')
  except UnicodeDecodeError:return pd.read_csv(io.BytesIO(data),encoding='cp949')
 raise ValueError('CSV 또는 XLSX 파일을 선택하세요.')
@app.post('/api/analyze')
async def upload(history:UploadFile=File(...),current:UploadFile=File(...),month:str=Form(...)):
 try:return analyze(await read(history),await read(current),month)
 except Exception as e:raise HTTPException(400,str(e))
@app.post('/api/export')
def export(body:dict):
 if len(body.get('전표',[]))>50000 or len(body.get('정기거래',[]))>50000:raise HTTPException(400,'최대 50,000건')
 b=io.BytesIO()
 with pd.ExcelWriter(b,engine='openpyxl') as w:
  for key,name in [('전표','전표 검토내역'),('정기거래','반복거래 누락후보')]:
   d=pd.DataFrame(body.get(key,[]))
   for c in d.select_dtypes(include='object'):d[c]=d[c].map(lambda x:"'"+x if isinstance(x,str) and x.startswith(('=','+','-','@')) else x)
   d.to_excel(w,index=False,sheet_name=name);ws=w.sheets[name];ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
   for col in ws.columns:
    letter=col[0].column_letter;ws.column_dimensions[letter].width=min(55,max(13,len(str(col[0].value))*2+4))
 b.seek(0);return StreamingResponse(b,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=TaxCheck_review.xlsx'})
