from pathlib import Path
import json, joblib, numpy as np, pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.tree import DecisionTreeClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_score, recall_score
ROOT=Path(__file__).parent
COLS=['전표번호','수임처','업종','거래일자','매입매출구분','거래처','계정과목','공급가액','부가세','합계금액','증빙구분','증빙번호']
ALIASES=dict(zip(['거래ID','관리업체','업종','거래일','구분','거래상대방','계정과목','공급가액','부가세','합계금액','증빙유형','증빙번호'],COLS))
NUM=['이전건수','주계정비율','금액비율']; CAT=['업종','매입매출구분','증빙구분','과거주계정']; ACC=['상품','원재료','소모품비','통신비','지급임차료','차량유지비','지급수수료','수도광열비','광고선전비','비품','매출']

def normalize(d):
 d=d.rename(columns={k:v for k,v in ALIASES.items() if k in d and v not in d}); missing=set(COLS)-set(d.columns)
 if missing: raise ValueError('필수 열 누락: '+', '.join(sorted(missing)))
 if not 1<=len(d)<=50000: raise ValueError('파일당 1~50,000행 지원')
 d=d[COLS+(['적요'] if '적요' in d else [])].copy().reset_index(drop=True)
 if '적요' not in d:d['적요']=''
 for c in d:
  if c not in ['공급가액','부가세','합계금액']:d[c]=d[c].fillna('').astype(str).str.strip()
 for c in ['공급가액','부가세','합계금액']:d[c]=pd.to_numeric(d[c].astype(str).str.replace(',','',regex=False),errors='coerce').replace([np.inf,-np.inf],np.nan)
 d['_date']=pd.to_datetime(d['거래일자'],errors='coerce',format='mixed');return d

def generate(seed=20261209,clients=91):
 rng=np.random.default_rng(seed);rows=[];current=[];truth=[]
 for c in range(clients):
  name=f'가상수임처-{c+1:03}';ind=['음식점','소매업','도매업','서비스업','제조업'][c%5];scale=rng.uniform(.5,3); cnt=0
  vendors=[('가상통신','통신비',55000,True),('가상임대','지급임차료',700000*scale,True),('가상전력','수도광열비',180000*scale,True),('가상주유','차량유지비',80000,False),('가상문구','소모품비',65000,False),('가상물류','지급수수료',180000,False),('가상매입', '원재료' if ind=='제조업' else '상품',500000*scale,False),('가상광고','광고선전비',250000,False),('가상판매','매출',600000*scale,False)]
  for month in range(1,13):
   for v,(vendor,base,amount,regular) in enumerate(vendors):
    if month==12 and regular and rng.random()<.11:continue
    n=1 if regular else int(rng.integers(1,6))
    for j in range(n):
     cnt+=1; acc=base
     if not regular and base!='매출' and rng.random()<.12:acc=rng.choice(['소모품비','비품','지급수수료'])
     a=int(round(amount*(rng.uniform(.97,1.03) if regular else rng.lognormal(0,.5))/100)*100); vat=round(a*.1); tid=f'{c+1:03}-{cnt:04}';ev=rng.choice(['세금계산서','신용카드','현금영수증']); date=f'2025-{month:02}-{min(27,3+j*4+v):02}';row=[tid,name,ind,date,'매출' if base=='매출' else '매입',vendor,acc,a,vat,a+vat,ev,'E-'+tid,''];
     if month<12:rows.append(row)
     else:
      err=False
      if base!='매출' and rng.random()<.11:row[6]=rng.choice([x for x in ACC[:-1] if x!=acc]);err=True
      if rng.random()<.04:row[7]*=4;row[8]*=4;row[9]*=4
      current.append(row);truth.append([tid,acc,int(err)])
      if rng.random()<.025:
       dup=row.copy();dup[0]+='-D';dup[10]='신용카드' if ev!='신용카드' else '세금계산서';dup[11]+='-D';current.append(dup);truth.append([dup[0],acc,int(err)])
 return pd.DataFrame(rows,columns=COLS+['적요']),pd.DataFrame(current,columns=COLS+['적요']),pd.DataFrame(truth,columns=['전표번호','정상계정','계정변형'])

def profiles(h):
 out={}
 for key,g in h.groupby(['수임처','매입매출구분','거래처'],sort=False):
  counts=g['계정과목'].value_counts(); counts=counts[counts.index!=''];n=len(g);a=g['공급가액'].abs().dropna();med=float(a.median()) if len(a) else np.nan
  out[key]={'n':n,'top':str(counts.index[0]) if len(counts) else '이력 없음','share':float(counts.iloc[0]/n) if len(counts) else 0,'median':med,'counts':{str(k):int(v) for k,v in counts.items()}}
 return out

def features(d,prof):
 result=[];details=[]
 for r in d.to_dict('records'):
  p=prof.get((r['수임처'],r['매입매출구분'],r['거래처']),{'n':0,'top':'이력 없음','share':0,'median':np.nan,'counts':{}});ratio=abs(r['공급가액'])/p['median'] if p['median']>0 else np.nan
  result.append([p['n'],p['share'],ratio,r['업종'],r['매입매출구분'],r['증빙구분'],p['top']]);details.append(p)
 return pd.DataFrame(result,columns=NUM+CAT),details

def train():
 h,c,t=generate();h=normalize(h);c=normalize(c);rng=np.random.default_rng(123);clients=np.array(sorted(h['수임처'].unique()));rng.shuffle(clients);trainc,validc,testc=clients[:63],clients[63:77],clients[77:];parts=[]; ys=[]
 # Training samples from Apr–Nov; only earlier months used to construct histories.
 for m in range(4,12):
  cut=pd.Timestamp(2025,m,1);past=h[h['_date']<cut];target=h[(h['_date'].dt.month==m)&h['수임처'].isin(trainc)];f,_=features(target,profiles(past));parts.append(f);ys.extend(target['계정과목'])
 x=pd.concat(parts,ignore_index=True); y=np.array(ys); fx,details=features(c,profiles(h));actual=t['정상계정'].to_numpy(); err=t['계정변형'].to_numpy().astype(bool);entered=c['계정과목'].to_numpy();val=c['수임처'].isin(validc).to_numpy();test=c['수임처'].isin(testc).to_numpy();eligible=np.array([p['n']>=3 for p in details])&(c['매입매출구분'].to_numpy()=='매입');metrics={};models={};opts={}
 for name,est in [('의사결정나무',DecisionTreeClassifier(max_depth=9,min_samples_leaf=12,random_state=123)),('로지스틱 회귀',LogisticRegression(max_iter=1500))]:
  prep=ColumnTransformer([('num',Pipeline([('impute',SimpleImputer(strategy='median')),('scale',StandardScaler())]),NUM),('cat',OneHotEncoder(handle_unknown='ignore'),CAT)]);model=Pipeline([('prep',prep),('model',est)]);model.fit(x,y);pred=model.predict(fx);conf=model.predict_proba(fx).max(axis=1);choices=[]
  for th in [.5,.6,.7,.8,.9]:
   flag=eligible&(conf>=th)&(pred!=entered);pr=precision_score(err[val],flag[val],zero_division=0);re=recall_score(err[val],flag[val],zero_division=0);f=2*pr*re/(pr+re) if pr+re else 0;choices.append((f,pr,re,th))
  opts[name]=max(choices);th=opts[name][3];flag=eligible&(conf>=th)&(pred!=entered);metrics[name]={'추천계정정확도':float(accuracy_score(actual[test],pred[test])),'계정변형발견율':float(recall_score(err[test],flag[test],zero_division=0)),'검토후보정밀도':float(precision_score(err[test],flag[test],zero_division=0)),'후보건수':int(flag[test].sum()),'발견건수':int((flag[test]&err[test]).sum()),'기준점':th,'검증F1':opts[name][0]};models[name]=model
 baseline_pred=np.array([p['top'] for p in details]);baseline_conf=np.array([p['share'] for p in details]);choices=[]
 for th in [.5,.6,.7,.8,.9]:
  flag=eligible&(baseline_conf>=th)&(baseline_pred!=entered);pr=precision_score(err[val],flag[val],zero_division=0);re=recall_score(err[val],flag[val],zero_division=0);choices.append((2*pr*re/(pr+re) if pr+re else 0,pr,re,th))
 best=max(choices);flag=eligible&(baseline_conf>=best[3])&(baseline_pred!=entered);metrics['과거 최빈 계정(비교 기준)']={'추천계정정확도':float(accuracy_score(actual[test],baseline_pred[test])),'계정변형발견율':float(recall_score(err[test],flag[test],zero_division=0)),'검토후보정밀도':float(precision_score(err[test],flag[test],zero_division=0)),'후보건수':int(flag[test].sum()),'발견건수':int((flag[test]&err[test]).sum()),'기준점':best[3],'검증F1':best[0]}
 selected=max(opts,key=lambda k:opts[k][:3]);info={'선정모델':selected,'학습건수':len(x),'검증수임처':len(validc),'테스트수임처':len(testc),'테스트전표':int(test.sum()),'테스트계정변형':int(err[test].sum()),'모델비교':metrics,'주의':'가상 자료의 계정 변형 탐지 성능만 평가. 실무 오류 발견율이나 전체 검토 성능이 아님.'};joblib.dump({'model':models[selected],'threshold':opts[selected][3]},ROOT/'models/model.joblib',compress=3);(ROOT/'models/metrics.json').write_text(json.dumps(info,ensure_ascii=False,indent=2));demoids=sorted(h['수임처'].unique())[:5];h[h['수임처'].isin(demoids)].drop(columns='_date').to_csv(ROOT/'data/history.csv',index=False,encoding='utf-8-sig');c[c['수임처'].isin(demoids)].drop(columns='_date').to_csv(ROOT/'data/current.csv',index=False,encoding='utf-8-sig');print(info)

def analyze(history,current,month):
 try: start=pd.Timestamp(month+'-01'); assert start.strftime('%Y-%m')==month
 except Exception:raise ValueError('검토월은 YYYY-MM 형식으로 입력하세요.')
 h=normalize(history);d=normalize(current);end=start+pd.offsets.MonthBegin(1)
 if h['_date'].isna().any() or d['_date'].isna().any():raise ValueError('거래일자 형식을 확인하세요.')
 if (h['_date']>=start).any():raise ValueError('과거 전표에는 검토월 이전 전표만 포함해 주세요.')
 if (~d['_date'].between(start,end,inclusive='left')).any():raise ValueError('당월 전표에는 검토월에 해당하는 전표만 포함해 주세요.')
 if not h['매입매출구분'].isin(['매입','매출']).all() or not d['매입매출구분'].isin(['매입','매출']).all():raise ValueError('매입매출구분은 매입 또는 매출로 입력하세요.')
 if h[['수임처','거래처','계정과목','매입매출구분']].eq('').any(axis=None) or h['공급가액'].isna().any():raise ValueError('과거 전표의 필수 항목과 금액을 확인해 주세요.')
 prof=profiles(h);x,details=features(d,prof);bundle=joblib.load(ROOT/'models/model.joblib');pred=bundle['model'].predict(x);conf=bundle['model'].predict_proba(x).max(axis=1);out=[]
 duplicate=d.duplicated(['수임처','_date','매입매출구분','거래처','공급가액','부가세'],keep=False)&d['거래처'].ne('')&d['공급가액'].notna();cross=d.groupby(['수임처','_date','매입매출구분','거래처','공급가액','부가세'],dropna=False)['증빙구분'].transform('nunique')>1
 for i,(r,p) in enumerate(zip(d.to_dict('records'),details)):
  notes=[];types=[];rec='';evidence='같은 거래처의 과거 전표가 없습니다.' if not p['n'] else f"과거 전표 {p['n']}건 중 {p['top']} {p['counts'].get(p['top'],0)}건"
  if r['매입매출구분']=='매입' and p['n']>=3 and conf[i]>=bundle['threshold'] and pred[i]!=r['계정과목']:
   rec=str(pred[i]);types.append('계정과목 확인');notes.append(f'현재 계정과목은 {r["계정과목"]}이며, AI 추천 계정과목은 {rec}입니다. 적요와 증빙을 확인해 주세요.')
  ratio=x.iloc[i]['금액비율']
  if p['n']>=3 and pd.notna(ratio) and ratio>=3:types.append('고액 거래 확인');notes.append(f'공급가액이 같은 거래처의 과거 거래금액(중앙값)보다 {ratio:.1f}배 수준입니다. 거래내용과 자산 계상 여부를 확인해 주세요.')
  if duplicate.iloc[i]:types.append('중복 계상 확인');notes.append('거래일자, 거래처, 금액이 같은 전표가 여러 건 있습니다'+(' (증빙구분이 다름)' if cross.iloc[i] else '')+'. 서로 다른 거래일 수 있으므로 증빙을 확인해 주세요.')
  if r['매입매출구분']=='매입' and p['n']<3:types.append('과거 거래내역 부족');notes.append('같은 거래처의 과거 전표가 3건 미만이므로 계정과목을 추천하지 않습니다.')
  form=[]
  if any(pd.isna(r[k]) for k in ['공급가액','부가세','합계금액']):form.append('금액 입력 확인')
  elif abs(r['공급가액']+r['부가세']-r['합계금액'])>.5:form.append('공급가액·부가세 합계 확인')
  if any(not r[k] for k in ['전표번호','수임처','거래처','계정과목','증빙구분']):form.append('필수 항목 확인')
  r.pop('_date');r.update({'점검번호':i+1,'확인구분':' / '.join(types) or '특이사항 없음','확인사항':' / '.join(notes) or '자동 점검에서 특이사항이 발견되지 않았습니다. 필요한 경우 증빙을 확인해 주세요.','추천계정과목':rec,'과거기장내역':evidence,'이전중앙값':p['median'],'형식점검':' / '.join(form),'우선검토':bool(set(types)-{'과거 거래내역 부족'}) or bool(form),'검토결과':'미검토','비고':''});out.append(r)
 # Missing recurring transaction candidates, only three consecutive complete preceding months, scoped to clients in current.
 missing=[];recent=h[(h['_date']>=start-pd.DateOffset(months=3))&(h['_date']<start)&(h['매입매출구분']=='매입')].copy();recent['_month']=recent['_date'].dt.to_period('M');curkeys=set(zip(d['수임처'],d['거래처'],d['매입매출구분']))
 for (cl,v),g in recent.groupby(['수임처','거래처']):
  if cl in set(d['수임처']) and g['_month'].nunique()==3 and (cl,v,'매입') not in curkeys:
   missing.append({'수임처':cl,'거래처':v,'이전계정과목':g['계정과목'].mode().iloc[0],'확인사항':'직전 3개월 동안 매월 매입 전표가 있었으나 당월 전표가 없습니다. 증빙 수집이 완료되었는지, 거래가 종료되었는지 확인해 주세요.','검토결과':'미검토','비고':''})
 return {'전표':json.loads(pd.DataFrame(out).to_json(orient='records',force_ascii=False)),'정기거래':missing,'검토월':month,'과거건수':len(h)}
if __name__=='__main__':train()
