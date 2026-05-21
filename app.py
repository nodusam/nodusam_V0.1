import streamlit as st
import feedparser
import pandas as pd
import FinanceDataReader as fdr
from datetime import datetime, timedelta
import json
import re
import requests
import urllib.parse
from bs4 import BeautifulSoup

# 1. 페이지 설정
st.set_page_config(page_title="글로벌 시황 & 국내 주식 대시보드 v2.3", layout="wide")

# 2. 유틸리티: 네이버 증권 종목 링크 생성
def make_naver_link(stock_name, suffix="", highlight=False):
    encoded_name = urllib.parse.quote(stock_name.encode('euc-kr'))
    url = f"https://finance.naver.com/search/search.naver?query={encoded_name}"
    
    if highlight:
        # 💡 컬러 하이라이트 스타일 (빨간색 배경 및 텍스트 강조)
        style = "color: #d32f2f; background-color: #ffebee; padding: 2px 5px; border-radius: 4px; text-decoration: none; font-weight: bold;"
        html = f"<a href='{url}' target='_blank' style='{style}'>{stock_name}</a>"
    else:
        html = f"<a href='{url}' target='_blank' style='color: #0068c9; text-decoration: none; font-weight: bold;'>{stock_name}</a>"
        
    if suffix:
        suffix_style = "color: #d32f2f;" if highlight else "color: #555;"
        html += f"<span style='font-size: 0.85em; font-weight:bold; margin-left:4px; {suffix_style}'>{suffix}</span>"
    return html

# 3. 글로벌 뉴스 수집
@st.cache_data(ttl=600)
def get_global_news():
    rss_url = "https://news.google.com/rss/search?q=글로벌+경제+OR+미국+증시+OR+국제+유가&hl=ko&gl=KR&ceid=KR:ko"
    try:
        feed = feedparser.parse(rss_url)
        news_list = []
        for entry in feed.entries[:20]:
            news_list.append({"title": entry.title, "link": entry.link})
        return news_list
    except Exception as e:
        st.error(f"뉴스 수집 실패: {e}")
        return []

# 4. 네이버 금융 실시간 크롤링 (수급 & 코스피200 선물)
@st.cache_data(ttl=60)
def get_korea_realtime_data():
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
    realtime_data = {
        'KOSPI_수급': {'개인': 0, '외국인': 0, '기관': 0},
        'KOSDAQ_수급': {'개인': 0, '외국인': 0, '기관': 0},
        '코스피200선물': (0.0, 0.0)
    }
    
    try:
        # 수급 데이터
        res_main = requests.get("https://finance.naver.com/", headers=headers, timeout=5)
        res_main.encoding = 'euc-kr'
        soup_main = BeautifulSoup(res_main.text, 'html.parser')
        
        def extract_sugub(area_class):
            sugub = {'개인': 0, '외국인': 0, '기관': 0}
            try:
                area = soup_main.find('div', class_=area_class)
                if not area: return sugub
                text_content = area.get_text(separator=' ')
                m_p = re.search(r'개인\s*([+-]?[\d,]+)', text_content)
                m_f = re.search(r'외국인\s*([+-]?[\d,]+)', text_content)
                m_i = re.search(r'기관\s*([+-]?[\d,]+)', text_content)
                
                if m_p: sugub['개인'] = int(m_p.group(1).replace(',', ''))
                if m_f: sugub['외국인'] = int(m_f.group(1).replace(',', ''))
                if m_i: sugub['기관'] = int(m_i.group(1).replace(',', ''))
            except: pass
            return sugub

        realtime_data['KOSPI_수급'] = extract_sugub('kospi_area')
        realtime_data['KOSDAQ_수급'] = extract_sugub('kosdaq_area')

        # 코스피 200 선물
        res_fut = requests.get("https://finance.naver.com/sise/sise_index.naver?code=FMAR", headers=headers, timeout=5)
        res_fut.encoding = 'euc-kr'
        soup_fut = BeautifulSoup(res_fut.text, 'html.parser')
        
        now_val_elem = soup_fut.find('span', id='now_value')
        change_elem = soup_fut.find('span', id='change_value_and_rate')
        
        if now_val_elem and change_elem:
            now_val = float(now_val_elem.text.replace(',', ''))
            change_val = float(change_elem.text.strip().split()[0].replace(',', ''))
            if 'nv01' in change_elem.get('class', []):
                change_val = -change_val
            realtime_data['코스피200선물'] = (now_val, change_val)

    except Exception: pass
    return realtime_data

# 5. 글로벌 주요 지수 수집
@st.cache_data(ttl=600)
def get_market_data():
    symbols = {
        '코스피': 'KS11', '코스닥': 'KQ11', '환율(USD/KRW)': 'USD/KRW',
        '나스닥': '^IXIC', '미 국채 10년물': '^TNX'
    }
    results = {}
    today = datetime.today()
    start_date = today - timedelta(days=7)
    
    for name, sym in symbols.items():
        try:
            df = fdr.DataReader(sym, start_date).dropna()
            latest, diff = df.iloc[-1]['Close'], df.iloc[-1]['Close'] - df.iloc[-2]['Close']
            results[name] = (latest, diff)
        except Exception:
            results[name] = (0, 0)
            
    update_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return results, update_time

# 💡 6. 모멘텀 & 수급 특징주 크롤링 (신규 추가)
@st.cache_data(ttl=600)
def get_market_momentum_data():
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
    result = {'limit_up': [], 'double_buy': [], 'foreign_buy': [], 'inst_buy': [], 'volume_surge': []}
    
    try:
        # 6-1. 전일/당일 상한가 (연속 상한가, 따상 판별 로직 추가)
        res_up = requests.get("https://finance.naver.com/sise/sise_upper.naver", headers=headers, timeout=5)
        res_up.encoding = 'euc-kr'
        soup_up = BeautifulSoup(res_up.text, 'html.parser')
        
        up_items = soup_up.select('a[href^="/item/main.naver?code="]')
        limit_up_list = []
        for a in up_items:
            name = a.text.strip()
            if not name: continue
            
            consecutive = 1
            tr = a.find_parent('tr')
            if tr:
                tds = tr.find_all('td')
                # 상한가 테이블에서 두 번째 항목이 '연속' 일수
                if len(tds) >= 4 and a in tds[3]:
                    try: consecutive = int(tds[1].text.strip())
                    except: pass
            
            if name not in [x[0] for x in limit_up_list]:
                limit_up_list.append((name, consecutive))
                
        result['limit_up'] = limit_up_list[:8]
        
        # 6-2. 수급 상위 (3일 연속 쌍끌이 탐색 로직 추가)
        def get_top_buys_with_code(sosok, investor):
            url = f"https://finance.naver.com/sise/sise_deal_rank_iframe.naver?sosok={sosok}&investor_gubun={investor}&type=buy"
            try:
                res = requests.get(url, headers=headers, timeout=5)
                res.encoding = 'euc-kr'
                soup = BeautifulSoup(res.text, 'html.parser')
                items = []
                for a in soup.select('a.tltle'):
                    code_match = re.search(r'code=(\d+)', a.get('href', ''))
                    code = code_match.group(1) if code_match else ''
                    items.append((a.text.strip(), code))
                return items
            except: return []
                
        f_items = get_top_buys_with_code('01', '9000') + get_top_buys_with_code('02', '9000')
        i_items = get_top_buys_with_code('01', '1000') + get_top_buys_with_code('02', '1000')
        
        f_dict, i_dict = dict(f_items), dict(i_items)
        double_buy_names = list(set([name for name in f_dict.keys() if name in i_dict]))
        
        double_buy_list = []
        for name in double_buy_names:
            code = f_dict[name]
            is_3days = False
            try:
                # 당일 쌍끌이 종목에 한해 최근 3거래일 매매동향 딥 다이브
                url = f"https://finance.naver.com/item/frgn.naver?code={code}"
                res = requests.get(url, headers=headers, timeout=2)
                res.encoding = 'euc-kr'
                soup = BeautifulSoup(res.text, 'html.parser')
                tables = soup.select('table.type2')
                if len(tables) >= 2:
                    trs = tables[1].select('tr[onmouseover]')
                    valid_count = 0
                    for tr in trs[:3]: # 최근 3일만 검사
                        tds = tr.select('td')
                        if len(tds) >= 7:
                            try:
                                inst = int(tds[5].text.strip().replace(',', ''))
                                fore = int(tds[6].text.strip().replace(',', ''))
                                if inst > 0 and fore > 0: valid_count += 1
                                else: break
                            except: break
                    if valid_count == 3: is_3days = True
            except: pass
            double_buy_list.append((name, is_3days))
            if len(double_buy_list) >= 5: break
            
        if double_buy_list:
            result['double_buy'] = double_buy_list
        else:
            result['foreign_buy'] = list(f_dict.keys())[:4]
            result['inst_buy'] = list(i_dict.keys())[:4]

        # 6-3. 거래량 급증 (모멘텀)
        res_vol = requests.get("https://finance.naver.com/sise/sise_quant_high.naver", headers=headers, timeout=5)
        res_vol.encoding = 'euc-kr'
        soup_vol = BeautifulSoup(res_vol.text, 'html.parser')
        result['volume_surge'] = [a.text.strip() for a in soup_vol.select('table.type_2 a.tltle')[:5]]
        
    except Exception: pass
    return result

# 7. LLM 분석 (파싱 에러 방지를 위해 다중 모델 지원 및 안정화 로직 원복)
@st.cache_data(ttl=3600)
def analyze_impact_with_llm(news_titles, api_key):
    if not api_key: return []
    clean_key = api_key.strip()
    
    model_list_url = f"https://generativelanguage.googleapis.com/v1beta/models?key={clean_key}"
    list_resp = requests.get(model_list_url)
    available_models = []
    
    if list_resp.status_code == 200:
        models_data = list_resp.json().get('models', [])
        available_models = [m['name'] for m in models_data if 'generateContent' in m.get('supportedGenerationMethods', [])]
    else:
        st.error("구글 API 인증 실패")
        return []

    preferences = [
        'models/gemini-1.5-flash-latest',
        'models/gemini-1.5-flash',
        'models/gemini-1.5-flash-8b',
        'models/gemini-1.0-pro'
    ]
    ordered_models = [pref for pref in preferences if pref in available_models] + [am for am in available_models if am not in preferences]

    headers = {'Content-Type': 'application/json'}
    news_text = "\n".join([f"- {title}" for title in news_titles])
    
    prompt = f"""
    너는 한국 주식 시장 전문 톱 애널리스트야. 글로벌 뉴스 헤드라인들을 분석해줘.
    [요구사항]
    1. 유의미한 테마를 선별.
    2. 중복/비슷한 뉴스는 하나로 묶고 앞에 "[🔥HOT]" 기호 붙이기.
    3. 수혜/피해를 입을 섹터와 대표적인 대장주 2~3종목 반드시 포함.
    4. 이슈 요약은 20자 이내 핵심 문구로 요약.
    [뉴스 헤드라인]\n{news_text}
    
    반드시 아래 JSON 배열 형식으로만 응답해.
    [{{ "이슈 요약": "...", "관련 섹터": "...", "호재/악재": "호재", "대표 종목": "...", "분석 이유": "..." }}]
    """
    
    successful_model = None
    response_json = None
    
    for target_model in ordered_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/{target_model}:generateContent?key={clean_key}"
        response = requests.post(url, headers=headers, json={"contents": [{"parts": [{"text": prompt}]}]})
        
        if response.status_code == 200:
            successful_model = target_model
            response_json = response.json()
            break
            
    if not successful_model:
        return []

    try:
        text_content = response_json['candidates'][0]['content']['parts'][0]['text']
        match = re.search(r'\[.*\]', text_content, re.DOTALL)
        if match: 
            return json.loads(match.group(0).strip())
    except Exception: 
        pass
        
    return []

# --- 6. UI 레이아웃 ---
with st.sidebar:
    st.header("⚙️ 설정")
    # 기존에 사용자에게 입력받던 st.text_input 부분은 지웁니다.
    # st.markdown("[API Key 발급...]") 도 지워도 됩니다.
    st.write("자동 AI 분석이 적용되어 있습니다.")

# 💡 Streamlit 서버의 '안전 금고(Secrets)'에서 API 키를 불러옵니다.
try:
    gemini_api_key = st.secrets["GEMINI_API_KEY"]
except KeyError:
    st.error("서버에 API 키가 설정되지 않았습니다.")
    gemini_api_key = None

st.title("🌐 글로벌 시황 & 국내 주식 대시보드 v2.3")
st.markdown("---")

# 시장 데이터 표시
market_data, update_time = get_market_data()
realtime_data = get_korea_realtime_data()

st.subheader(f"📊 주요 지표 (업데이트: {update_time})")
cols = st.columns(6)

display_metrics = [
    ('코스피', market_data['코스피'][0], market_data['코스피'][1]),
    ('코스닥', market_data['코스닥'][0], market_data['코스닥'][1]),
    ('코스피200 선물', realtime_data['코스피200선물'][0], realtime_data['코스피200선물'][1]),
    ('나스닥', market_data['나스닥'][0], market_data['나스닥'][1]),
    ('환율(USD/KRW)', market_data['환율(USD/KRW)'][0], market_data['환율(USD/KRW)'][1]),
    ('미 국채 10년물', market_data['미 국채 10년물'][0], market_data['미 국채 10년물'][1])
]

def get_sugub_html(sugub_dict):
    html = "<div style='font-size: 13px; margin-top: -15px; margin-bottom: 15px; color: #666;'>"
    for entity, val in sugub_dict.items():
        color = "#ff4b4b" if val > 0 else "#0068c9" if val < 0 else "gray"
        sign = "+" if val > 0 else ""
        html += f"{entity} <span style='color: {color}; font-weight: bold;'>{sign}{val:,}</span>&nbsp;&nbsp;"
    return html + "</div>"

for i, col in enumerate(cols):
    metric_name, latest, diff = display_metrics[i]
    if '환율' in metric_name:
        value_str, delta_str, delta_color = f"{latest:,.1f} 원", f"{diff:,.1f} 원", "inverse"
    elif '국채' in metric_name:
        value_str, delta_str, delta_color = f"{latest:,.3f} %", f"{diff:,.3f} %p", "inverse"
    else:
        value_str, delta_str, delta_color = f"{latest:,.2f}", f"{diff:,.2f}", "normal"
        
    with col:
        st.metric(label=metric_name, value=value_str, delta=delta_str, delta_color=delta_color)
        if metric_name == '코스피': st.markdown(get_sugub_html(realtime_data['KOSPI_수급']), unsafe_allow_html=True)
        elif metric_name == '코스닥': st.markdown(get_sugub_html(realtime_data['KOSDAQ_수급']), unsafe_allow_html=True)
            
st.markdown("---")

# 하단 영역
col_news, col_analysis = st.columns([1, 2])
news_data = get_global_news()

with col_news:
    st.subheader("📰 최신 글로벌 헤드라인")
    if not news_data:
        st.warning("수집된 뉴스가 없습니다.")
    else:
        for news in news_data:
            st.markdown(f"- [{news['title']}]({news['link']})")

with col_analysis:
    st.subheader("🤖 AI 딥러닝 종목 분석")
    if not gemini_api_key:
        st.info("👈 좌측 사이드바에 API Key를 입력하세요.")
    elif news_data:
        with st.spinner("AI가 뉴스를 분석하고 대장주를 탐색 중입니다..."):
            news_titles = [n['title'] for n in news_data]
            analysis_results = analyze_impact_with_llm(news_titles, gemini_api_key)
            
            if analysis_results:
                for res in analysis_results:
                    issue, sector, sentiment, stocks, reason = res.get("이슈 요약", "-"), res.get("관련 섹터", "-"), res.get("호재/악재", "-"), res.get("대표 종목", "-"), res.get("분석 이유", "-")
                    label_icon, st_color = ("🔴", "red") if "호재" in sentiment else ("🔵", "blue") if "악재" in sentiment else ("⚪", "grey")

                    with st.expander(f"{label_icon} {issue} | {sector}"):
                        c1, c2 = st.columns([1, 1])
                        with c1:
                            st.markdown(f"**📊 판정:** :{st_color}[{sentiment}]")
                            st.markdown(f"**🏗️ 관련 섹터:** {sector}")
                        with c2:
                            items = re.split(r'[,/]', stocks)
                            linked_items = []
                            for item in items:
                                if not item.strip(): continue
                                match = re.match(r'([^\(]+)(\(.*?\))?', item.strip())
                                if match:
                                    linked_items.append(make_naver_link(match.group(1).strip(), match.group(2) if match.group(2) else ""))
                                else:
                                    linked_items.append(f"<span style='font-weight:bold;'>{item}</span>")
                            st.markdown(f"**🚀 대표 종목:** {', '.join(linked_items)}", unsafe_allow_html=True)
                        st.divider()
                        st.markdown(f"**📝 분석 이유**\n\n{reason}")
            else:
                st.error("AI 분석 결과를 파싱하지 못했습니다.")

    # 💡 신규 기능: 시장 모멘텀 특징주 섹션
    st.markdown("<br><hr style='margin: 10px 0px;'>", unsafe_allow_html=True)
    st.subheader("🔥 시장 모멘텀 & 수급 특징주 (실시간)")
    
    momentum_data = get_market_momentum_data()
    
    # 3등분 카드 레이아웃
    mc1, mc2, mc3 = st.columns(3)
    
    with mc1:
        with st.container(border=True):
            st.markdown("##### 🚀 전일/당일 상한가")
            if momentum_data['limit_up']:
                for name, consecutive in momentum_data['limit_up']:
                    # 💡 2연상 이상일 경우 불꽃 마크와 함께 컬러 하이라이트
                    if consecutive >= 2:
                        st.markdown(f"- {make_naver_link(name, f'({consecutive}연상🔥)', highlight=True)}", unsafe_allow_html=True)
                    else:
                        st.markdown(f"- {make_naver_link(name)}", unsafe_allow_html=True)
            else:
                st.write("상한가 종목 없음")
                
    with mc2:
        with st.container(border=True):
            st.markdown("##### 💸 주요 수급주")
            if momentum_data.get('double_buy'):
                st.caption("✨ 외국인+기관 동시 순매수")
                for name, is_3days in momentum_data['double_buy']:
                    # 💡 3일 연속 쌍끌이 종목일 경우 컬러 하이라이트
                    if is_3days:
                        st.markdown(f"- {make_naver_link(name, '(3일연속 쌍끌이🔥)', highlight=True)}", unsafe_allow_html=True)
                    else:
                        st.markdown(f"- {make_naver_link(name)}", unsafe_allow_html=True)
            else:
                st.caption("외국인 순매수 TOP")
                for stock in momentum_data['foreign_buy']:
                    st.markdown(f"- {make_naver_link(stock)}", unsafe_allow_html=True)
                st.caption("기관 순매수 TOP")
                for stock in momentum_data['inst_buy']:
                    st.markdown(f"- {make_naver_link(stock)}", unsafe_allow_html=True)
                    
    with mc3:
        with st.container(border=True):
            st.markdown("##### 🌊 거래량 급증 (모멘텀)")
            if momentum_data['volume_surge']:
                for stock in momentum_data['volume_surge']:
                    st.markdown(f"- {make_naver_link(stock)}", unsafe_allow_html=True)
            else:
                st.write("데이터 없음")