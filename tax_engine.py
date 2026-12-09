"""Limited corporate-tax adjustment calculator for 2026 domestic corporation demo."""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

LAW21='법인세법 제21조'
LAW23='법인세법 제23조, 시행령 제32조'
KINDS=('익금산입','손금불산입','손금산입','익금불산입')
DISPOSALS=('유보','△유보','기타사외유출','상여','배당','기타소득','기타')

def money(v, signed=False):
    if isinstance(v,bool) or v is None or str(v).strip()=='':raise ValueError('금액을 입력해 주세요.')
    try:n=Decimal(str(v).replace(',','').strip())
    except InvalidOperation:raise ValueError('금액은 원 단위 숫자로 입력해 주세요.')
    if not n.is_finite() or n!=n.to_integral_value() or abs(n)>10**15 or (not signed and n<0):raise ValueError('금액 범위를 확인해 주세요. 원 단위 정수만 지원합니다.')
    return int(n)

def scan_ledger(df):
    cols=['거래일자','계정과목','적요','차변금액','대변금액']
    if not set(cols).issubset(df.columns):raise ValueError('필수 열: '+', '.join(cols))
    if not 1<=len(df)<=10000:raise ValueError('원장은 1~10,000행을 지원합니다.')
    result=[]
    for i,r in enumerate(df.fillna('').to_dict('records')):
        day=str(r['거래일자'])[:10]
        try:dt=date.fromisoformat(day)
        except ValueError:raise ValueError(f'{i+2}행: 거래일자는 YYYY-MM-DD 형식으로 입력해 주세요.')
        if dt.year!=2026:raise ValueError(f'{i+2}행: 2026년 전표만 지원합니다.')
        acc=str(r['계정과목']).strip();memo=str(r['적요']).strip()
        debit=money(r['차변금액'] if r['차변금액']!='' else 0);credit=money(r['대변금액'] if r['대변금액']!='' else 0)
        if not acc:raise ValueError(f'{i+2}행: 계정과목을 입력해 주세요.')
        t=re.sub(r'\s+','',acc+' '+memo)
        if re.search(r'선급법인세|미지급법인세|이연법인세|법인세환급|법인세중간예납|중간예납',t):
            category='비용 계상 여부 확인';basis=LAW21;reason='자산·부채 계정 또는 세금 환급·중간예납일 수 있습니다. 당기 비용인지 확인하세요.'
        elif re.search(r'법인세|법인지방소득세|가산세|벌금|과태료|과료|가산금|강제징수비',t):
            category='손금불산입 검토';basis=LAW21;reason='법인세, 법인지방소득세, 세법상 가산세 또는 법정 벌과금에 해당하는지 확인하세요. 당기 비용으로 반영된 금액만 조정하세요.'
        elif re.search(r'제세공과금|세금과공과|자동차세|재산세|인지세|등록면허세|취득세|부가세|부가가치세',t):
            category='세금과 공과금 확인';basis=LAW21;reason='세목, 업무관련성, 자산 취득원가 포함 여부 및 매입세액 예외를 확인하세요. 자동 조정하지 않습니다.'
        else:continue
        if credit:reason+=' 대변 또는 취소 전표가 포함되어 있어 순비용과 중복 조정 여부를 확인하세요.'
        result.append({'번호':i+1,'거래일자':day,'계정과목':acc,'적요':memo,'차변금액':debit,'대변금액':credit,'검토구분':category,'검토의견':reason,'근거':basis,'참고금액':max(0,debit-credit)})
    return result

def depreciation(book,limit,prior):
    book,limit,prior=map(money,(book,limit,prior))
    excess=max(0,book-limit);short=max(0,limit-book);release=min(prior,short)
    return {'회사계상액':book,'상각범위액':limit,'전기이월상각부인액':prior,'당기상각부인액':excess,'시인부족액':short,'당기추인액':release,'차기이월상각부인액':prior+excess-release}

def summarize(profit,items):
    profit=money(profit,True)
    if not isinstance(items,list) or len(items)>10000:raise ValueError('조정 항목 수를 확인해 주세요.')
    plus=minus=0;clean=[];seen=set()
    for r in items:
        ident=str(r.get('id',''));name=str(r.get('항목','')).strip();kind=r.get('조정구분');disp=r.get('소득처분');amt=money(r.get('금액'))
        if not ident or ident in seen or not name or kind not in KINDS or disp not in DISPOSALS or amt<=0:raise ValueError('조정 항목, 금액, 소득처분 및 중복 여부를 확인해 주세요.')
        seen.add(ident)
        if kind in KINDS[:2]:plus+=amt
        else:minus+=amt
        clean.append({'항목':name,'조정구분':kind,'금액':amt,'소득처분':disp,'근거':str(r.get('근거',''))})
    return {'결산서상당기순손익':profit,'익금산입및손금불산입':plus,'손금산입및익금불산입':minus,'조정후소득금액':profit+plus-minus,'조정내역':clean}
