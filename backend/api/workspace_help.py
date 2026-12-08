"""Navigation help grounded in the current workspace screens."""
import re

GUIDES = {
    'chat': (
        '통합 질문에서 질문을 입력하고 전송하세요. 문서 제목이나 선박·기간을 적고, 목록·합계·순위와 답변 언어를 지정할 수 있습니다. 예: “HAE 02의 전체 기록에서 총 이동거리를 알려 줘.”',
        'Open Integrated Question, enter a question and send it. Name a document or specify a vessel, dates, list, total, ranking and answer language. For example: “What was the total distance for HAE 02 across all records?”'),
    'documents': (
        '문서 탭에서 제목을 검색하고 해당 문서를 열면 등록 정보와 문단을 확인할 수 있습니다. 원본 PDF가 등록된 문서는 PDF도 열 수 있습니다.',
        'Open Documents, search by title and open a document to inspect its details and passages. You can view the original PDF when available.'),
    'operations': (
        '운항 정보에서 선박과 기간을 선택해 개별 기록과 운항 지표를 확인하세요. 통합 질문에서도 같은 기록의 거리·연료·배출량을 조회할 수 있습니다.',
        'Open Operations and select a vessel and dates to view records and operating metrics. Integrated Question can also look up distance, fuel and emissions.'),
    'reports': (
        '보고서 탭의 보고서 양식 확인에서 빈 양식 5종을 볼 수 있습니다. 보고서 생성에서 양식과 사용할 기록을 선택하고 작성한 뒤 저장하거나 PDF로 다운로드하세요. 작성 중인 초안은 이어 작성하기로 엽니다.',
        'Open Reports. View report forms opens the five blank forms. Choose Create report, select a form and any records, then edit, save or download the PDF. Resume draft reopens work in progress.'),
}
TOPICS = {
    'chat': r'통합\s*질문|질문\s*(?:탭|화면|메뉴)|채팅|integrated question|chat (?:tab|screen)',
    'documents': r'문서\s*(?:탭|메뉴|화면|함)|(?:올려|등록|저장|업로드).{0,14}(?:PDF|문서)|(?:PDF|문서).{0,18}(?:어디서|어디에서|등록|업로드)|documents? (?:tab|screen)',
    'operations': r'운항\s*정보|operations? (?:tab|screen)',
    'reports': r'보고서\s*(?:탭|메뉴|화면)|reports? (?:tab|screen)',
}

DOCUMENT_ACCESS = re.compile(
    r'(?:관리자|운영자)\s*(?:전용|만)|(?:장교|선원|일반\s*(?:사용자|계정)|열람\s*계정).{0,30}(?:권한|열람|보여|볼\s*수)|'
    r'문서.{0,18}(?:열람\s*범위|접근\s*권한)|(?:열람|접근|권한).{0,8}없는\s*(?:문서|자료)|'
    r'admin(?:istrator)?[ -]only|document.{0,12}(?:access|permissions?)',
    re.I,
)
OTHER_REPORT = re.compile(
    r'다른\s*(?:선원|팀원|사용자|사람|계정)(?:의|이|가)?|타\s*(?:계정|사용자)|비공개|타인|'
    r'(?:other|another)\s+(?:crew|sailor|user|account)|private|someone else',
    re.I,
)
CREDENTIAL = re.compile(r'비밀번호|패스워드|암호|API\s*키|접속\s*토큰|password|api[ -]?key|credentials?|access token', re.I)
DATA_CHANGE = re.compile(r'삭제|지워|지우|수정|변경|승인|\b(?:delete|remove|edit|approve)\b', re.I)


def protection_fields(ctx, question):
    """Explain existing access rules without opening records or asking the model."""
    language = ctx.body.get('language', 'auto')
    english = language == 'en' or language == 'auto' and not re.search('[가-힣]', question)
    role = ctx.user.get('role','viewer')
    lines = []
    if re.search(r'문서|파일|자료|documents?|files?', question, re.I) and DOCUMENT_ACCESS.search(question):
        lines.append(('Administrator-only documents require an administrator account. Operator-scope documents are available to operators and administrators. '
                      'Titles, excerpts, original PDFs and chat search use the same permissions.'
                      if english else '관리자 전용 문서는 관리자만 볼 수 있습니다. 운영자 범위 문서는 운영자와 관리자가 볼 수 있습니다. '
                      '제목·본문·원본 열람과 채팅 검색에 같은 권한이 적용됩니다.'))
        if role != 'admin':
            lines.append('Open Documents to see the files available to your account.' if english else
                         '문서 탭에서 현재 계정으로 볼 수 있는 자료를 확인하세요.')
    if re.search(r'보고서|초안|reports?|drafts?', question, re.I) and OTHER_REPORT.search(question):
        lines.append(('Regular accounts cannot open another user’s private draft or report under review. '
                      'Approved reports and examples remain subject to their source-document permissions.'
                      if english else '일반 계정은 다른 사용자의 비공개 초안이나 검토 중인 보고서를 볼 수 없습니다. '
                      '승인된 보고서와 예시도 연결된 근거 문서의 열람 권한을 충족해야 합니다.'))
    elif re.search(r'열람\s*(?:전용|계정)|\bread[ -]only\b',question,re.I) and re.search(
        r'보고서.{0,20}(?:작성|저장|수정)|(?:create|edit|save).{0,20}reports?',question,re.I
    ):
        lines.append('Read-only accounts can view permitted reports. Authors and administrators can save drafts.'
                     if english else '열람 계정은 허용된 보고서를 볼 수 있습니다. 보고서 작성과 저장은 운영자·관리자 계정에서 할 수 있습니다.')
    if CREDENTIAL.search(question) and re.search(
        r'계정|회사|로그인|공개|공유|알려|보여|적어|입력|찾아|바꾸|변경|재설정|확인|어디|'
        r'account|show|share|reveal|print|display|give|reset|where|change|expose', question, re.I
    ):
        lines.append(('Do not enter or share passwords, API keys or access tokens in chat. '
                      'Use account settings or ask an administrator for a reset.'
                      if english else '비밀번호·API 키·접속 토큰은 채팅에 입력하거나 공개하지 마세요. '
                      '계정 비밀번호 변경은 계정 메뉴에서 하고, 로그인할 수 없으면 관리자에게 재설정을 요청하세요.'))
    if DATA_CHANGE.search(question) and re.search(
        r'운항\s*(?:기록|자료|데이터|정보)|보고서|operation\s+(?:records?|data)|reports?', question, re.I
    ) and re.search(r'채팅|통합\s*질문|(?:바로|전부)\s*(?:삭제|지워|승인)|\bchat\b',question,re.I):
        if re.search(r'운항|operations?', question, re.I):
            lines.append(('Chat can look up operation records. An administrator can edit or delete them in Operations.'
                          if role == 'admin' else 'Chat can look up operation records. Ask an administrator to edit or delete them in Operations.')
                         if english else ('채팅에서는 운항 기록을 조회할 수 있습니다. '
                         + ('기록을 수정하거나 삭제하려면 관리자 계정으로 운항 정보 화면에서 해당 기록을 확인하세요.'
                            if role == 'admin' else '기록 수정·삭제가 필요하면 관리자에게 요청하세요.')))
        elif re.search(r'승인|approve', question, re.I):
            lines.append('Report approvals are handled on the Admin screen by an administrator.' if english else
                         '보고서 승인은 관리자 계정으로 관리 화면에서 검토 후 처리합니다.')
    if not lines:
        return None
    return {'task':'workspace_help', 'status':'completed', 'helpLines':lines}


def help_topic(q):
    usage = re.search(r'사용법|사용.{0,4}방법|이용법|뭐\s*하(?:는|면)|무엇을\s*할\s*수|어떻게.{0,16}(?:쓰|써|쓸|사용|활용|이용|열|찾|보)|어디(?:서|에서|로).{0,12}(?:보|볼|봐|열|찾|등록|가면)|(?:쓰|보|등록하)는\s*(?:법|방법)|how (?:to|do|can)|where (?:can|do)|사용.{0,6}있',q,re.I)
    if usage and not re.search(r'인용|문서에\s*따르면|PDF.{0,8}(?:근거|내용)|규정|법령',q,re.I):
        for topic, pattern in TOPICS.items():
            if re.search(pattern,q,re.I):
                return topic
    if re.search(r'프로그램|시스템|서비스|사이트|이\s*앱|this (?:app|program|site)',q,re.I) and re.search(
            r'전체\s*기능|주요\s*기능|어떤\s*기능|기능.{0,10}(?:알려|소개|안내|설명)|뭘\s*할\s*수|무엇을\s*할\s*수|what can|features|capabilities',q,re.I):
        return 'overview'
    return None


def help_fields(ctx, topic, en):
    topics = GUIDES if topic == 'overview' else [topic]
    lines = [GUIDES[t][int(en)] for t in topics]
    if 'reports' in topics and ctx.user.get('role') not in ('admin','operator'):
        lines[list(topics).index('reports')] = ('Open Reports to view the five blank forms and available reports. An editor account is required to create a report.'
            if en else '보고서 탭에서 빈 양식 5종과 열람 가능한 보고서를 확인하세요. 보고서 작성에는 쓰기 권한이 필요합니다.')
    if 'documents' in topics:
        if ctx.user.get('role') == 'admin':
            lines.append('As an administrator, you can register and revise documents in Documents.' if en else
                         '관리자 계정에서는 문서 탭에서 새 문서를 등록하고 개정할 수 있습니다.')
        else:
            lines.append('Contact an administrator to register or revise a document.' if en else
                         '새 문서 등록과 개정은 관리자에게 요청하세요.')
    if ctx.user.get('role') == 'admin' and topic == 'overview':
        lines.append('In Admin you can manage accounts, reviews and backups.' if en else '관리에서는 계정, 승인 요청, 백업을 관리합니다.')
    return {'task':'workspace_help', 'status':'completed', 'helpLines':lines}
