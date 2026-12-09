from pathlib import Path
import io,json,pandas as pd
from fastapi import FastAPI,UploadFile,File,Form,HTTPException
from fastapi.responses import FileResponse,StreamingResponse
from engine import analyze, COLS
ROOT=Path(__file__).parent
app=FastAPI(title='TaxCheck AI v1.2.2')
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
async def read(file, label):
 data=await file.read(15*1024*1024+1)
 if len(data)>15*1024*1024:raise ValueError(label+': 파일당 최대 15MB')
 if not data:raise ValueError(label+': 빈 파일입니다.')
 # Detect actual file contents, since some browsers omit or alter filenames.
 if data.startswith(b'PK\x03\x04'):
  import zipfile
  try:
   with zipfile.ZipFile(io.BytesIO(data)) as z:
    if 'xl/workbook.xml' not in z.namelist():raise ValueError('ZIP 압축을 먼저 해제한 후 CSV 또는 XLSX 파일을 선택하세요.')
    if sum(i.file_size for i in z.infolist())>100*1024*1024:raise ValueError('압축 해제된 파일이 너무 큽니다.')
   return pd.read_excel(io.BytesIO(data),engine='openpyxl')
  except ValueError as e:raise ValueError(label+': '+str(e)) from e
  except Exception as e:raise ValueError(label+': XLSX 파일을 읽을 수 없습니다.') from e
 if data.startswith(b'\xd0\xcf\x11\xe0'):
  raise ValueError(label+': 구형 XLS 형식은 Excel에서 XLSX로 저장해 주세요.')
 encodings=['utf-16'] if data.startswith((b'\xff\xfe',b'\xfe\xff')) else ['utf-8-sig','cp949']
 for encoding in encodings:
  try:
   decoded=data.decode(encoding)
  except UnicodeDecodeError:continue
  if '\x00' in decoded:break
  try:
   df=pd.read_csv(io.StringIO(decoded))
   if len(df.columns)<2:raise ValueError('CSV 열 구분 또는 파일 형식 확인')
   return df
  except Exception as e:raise ValueError(label+': CSV 내용을 읽을 수 없습니다. CSV 또는 XLSX 양식인지 확인하세요.') from e
 raise ValueError(label+': CSV 또는 XLSX 파일 내용을 읽을 수 없습니다.')
@app.post('/api/analyze')
async def upload(history:UploadFile=File(...),current:UploadFile=File(...),month:str=Form(...)):
 try:return analyze(await read(history,'과거 전표'),await read(current,'당월 전표'),month)
 except Exception as e:raise HTTPException(400,str(e))
@app.post('/api/export')
def export(body:dict):
 if len(body.get('전표',[]))>50000 or len(body.get('정기거래',[]))>50000:raise HTTPException(400,'최대 50,000건')
 b=io.BytesIO()
 with pd.ExcelWriter(b,engine='openpyxl') as w:
  for key,name in [('전표','전표 검토내역'),('정기거래','정기 거래 누락 의심')]:
   d=pd.DataFrame(body.get(key,[])).rename(columns={'과거기장내역':'과거 전표내역','이전중앙값':'과거 거래금액 중앙값','형식점검':'전표 입력 오류','우선검토':'검토 대상','추천계정과목':'추천 계정과목','확인구분':'확인 구분','확인사항':'확인사항','검토결과':'검토 결과','이전계정과목':'과거 계정과목'})
   for c in d.select_dtypes(include='object'):d[c]=d[c].map(lambda x:"'"+x if isinstance(x,str) and x.startswith(('=','+','-','@')) else x)
   d.to_excel(w,index=False,sheet_name=name);ws=w.sheets[name];ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
   for col in ws.columns:
    letter=col[0].column_letter;ws.column_dimensions[letter].width=min(55,max(13,len(str(col[0].value))*2+4))
 b.seek(0);return StreamingResponse(b,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=TaxCheck_review.xlsx'})
