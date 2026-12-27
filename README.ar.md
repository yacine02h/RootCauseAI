<div dir="rtl">

# TriageGraph

**الصق Stack Trace من الإنتاج ← تحصل على السبب الجذري، والـ Commit الذي يُرجَّح أنه سبّب العطل، وخطة إصلاح، ونقطة توقف قبل أن يلمس الوكيل مستودعك.**

[English README](README.md) · [MIT License](LICENSE)

وكيل ذكاء اصطناعي متعدد الخطوات مبني بـ **LangGraph** و **FastAPI**، مع لوحة تتبّع حيّة بـ
**React / TypeScript**. يقرأ الـ Stack Trace أو الـ Logs، يستخرج الإطار الفاشل، يفحص آخر التعديلات على
الملف المتأثر عبر **GitHub API**، يربط العطل بالأعطال السابقة (**RAG**)، ثم يُخرج تقرير **Root Cause
Analysis** مع خطة إصلاح — **ويتوقف** عند نقطة Human-in-the-loop قبل فتح أي Issue أو تنفيذ أي إجراء.

## الفكرة والمشكلة

عندما يسقط سيرفر أو يظهر خطأ في الإنتاج، يضيع المهندسون وقتاً طويلاً في: قراءة آلاف الأسطر من الـ Logs،
والبحث عن آخر Commit قد يكون السبب، ومحاولة تذكّر إن كان هذا العطل قد حدث سابقاً. TriageGraph يقوم
بالقراءة والربط وصياغة التقرير آلياً، ويُبقي **القرار** بيد الإنسان.

## مخطط التدفق

```mermaid
flowchart TD
    A[Log / Stack Trace<br/>POST /api/triage] --> B[1 · parse_logs<br/>الإطار الفاشل + fingerprint]
    B --> C1[2a · inspect_git<br/>commits · diffs · مقتطف الكود]
    B --> C2[2b · search_memory<br/>بحث RAG في الأعطال السابقة]
    C1 --> D[3 · analyze_root_cause<br/>السبب · الخطورة · الأدلة]
    C2 --> D
    D --> E[4 · plan_remediation<br/>خطوات · مسودة Patch · Rollback]
    E --> F{5 · human_approval<br/>interrupt&#40;&#41;}
    F -- رفض / تعديل --> E
    F -- اعتماد --> G[6 · execute_action<br/>GitHub Issue + تقرير RCA]
    G --> H[(ذاكرة الأعطال<br/>للمرة القادمة)]
```

`inspect_git` و `search_memory` يعملان **بالتوازي** في نفس الخطوة (fan-out من الـ parser) ثم يُدمجان
قبل التحليل.

## المميزات التقنية

| الميزة | المكان في الكود | ما تفعله فعلاً |
| --- | --- | --- |
| **Multi-Node Agentic Workflow** | `backend/app/graph/` | 7 عقد في `StateGraph` مع fan-out/fan-in حقيقي وحلقة مراجعة شرطية. |
| **GitHub Tool Integration** | `tools/github_tool.py` | يحوّل مسار الحاوية (`/srv/app/clients/gateway.py`) إلى مسار داخل المستودع، يجلب الـ Commits والـ Diffs ومقتطف الكود حول السطر الفاشل، ويكتشف إن كان الـ diff يلامس ذلك السطر. |
| **Incident Memory (RAG)** | `memory/` | بصمة ثابتة للعطل + بحث تشابه cosine. مخزن JSON بلا تبعيات افتراضياً، أو ChromaDB اختيارياً. |
| **Human-in-the-Loop** | `graph/nodes.py`, `services/runner.py` | `interrupt()` حقيقي من LangGraph + `Command(resume=…)`: الرفض أو التعديل يُعيد التخطيط، والاعتماد يُنفّذ. مع حفظ تاريخ كل القرارات. |
| **Live Trace Streaming (SSE)** | `core/events.py`, `api/routes.py` | كل عقدة تنشر أحداثاً مُهيكلة إلى Hub مع مخزن إعادة تشغيل و`seq` تصاعدي، فتُستأنف الواجهة دون فقدان أي خطوة. |
| **Graceful degradation** | `core/llm.py`, `graph/heuristics.py` | بدون `OPENAI_API_KEY` يكمل الوكيل التحقيق كاملاً بقاعدة معرفة حتمية؛ ورد الموديل يُدمج فوق خط الأساس فلا ينقص التقرير شيء. |

<div dir="rtl">

## التشغيل السريع

```bash
# كل شيء عبر Docker (الواجهة على 8080)
cp backend/.env.example backend/.env
docker compose up --build
```

أو محلياً:

```bash
# الطرفية 1 — Backend (Python 3.11+)
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# الطرفية 2 — Frontend (Node 20+)
cd frontend && npm install && npm run dev            # http://localhost:5173
```

**لا حاجة لأي API key.** بدون مفاتيح يعمل الوكيل بقاعدة المعرفة الحتمية ويكتفي بـ dry-run لـ GitHub،
والحالة ظاهرة في `/api/health` وفي رأس الواجهة. أضف `OPENAI_API_KEY` لتشغيل الاستدلال بالموديل، و
`GITHUB_TOKEN` لفتح Issues حقيقية.

## جرّبه في 20 ثانية

1. افتح الواجهة واختر أحد النماذج الجاهزة (Python · Node · Java · Go).
2. اضغط **Run triage →** وشاهد العقد تُضيء واحداً بعد الآخر.
3. يتوقف الـ Graph عند **Human approval** — البطاقة تعرض السبب الجذري والأدلة والـ Commit المشتبه به
   وخطة الإصلاح.
4. اضغط **✎ Request changes** واكتب `add a rollback drill` → يُعاد التخطيط ويتوقف عند المراجعة 1.
   أو اضغط **✓ Approve & execute**.
5. عند الاعتماد: يُكتب التقرير في `backend/reports/<incident-id>.md`، ويُخزَّن العطل في الذاكرة (فتُصنَّف
   الأعطال المشابهة القادمة كـ **recurring**)، ويُفتح GitHub Issue إن توفّر التوكن.

## الـ API

| الطريقة | المسار | الوظيفة |
| --- | --- | --- |
| `POST` | `/api/triage` | بدء تحقيق → `202 {incident_id, stream_url, status_url}` |
| `GET` | `/api/triage/{id}/stream` | **SSE** للتتبّع الحيّ |
| `GET` | `/api/triage/{id}` | لقطة: الحالة، الموافقة المعلّقة، الحالة الكاملة، الـ trace |
| `POST` | `/api/triage/{id}/approve` | استئناف الـ Graph: `{decision: approve\|reject\|edit, feedback?}` |
| `GET` | `/api/triage/{id}/report` | تقرير RCA بصيغة Markdown |
| `GET` | `/api/incidents` · `/api/memory` · `/api/health` | الفحوصات والذاكرة |

```bash
curl -s -X POST http://127.0.0.1:8000/api/triage \
  -H 'content-type: application/json' \
  -d '{"log_text":"ConnectionError: Connection refused: gateway.internal:443","repo":"acme/payments-api"}'

curl -N http://127.0.0.1:8000/api/triage/<incident_id>/stream
```

أمثلة طلبات جاهزة في [`docs/api.http`](docs/api.http)، والتفاصيل الكاملة في
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## الاختبارات

```bash
cd backend
python -m tests.test_log_parser    # تحليل Python / Node / Java / Go + ثبات البصمة
python -m tests.test_memory        # البحث في الذاكرة، الثبات على القرص، التضمينات
python -m tests.test_graph         # التدفق الكامل: توقف → تعديل → اعتماد → تنفيذ
python -m tests.test_api_live      # سيرفر uvicorn حقيقي: HTTP + SSE + 409/404
python -m tests.test_github_live   # GitHub API حقيقي (يتخطى نفسه دون إنترنت)

cd frontend && npm run lint && npm run typecheck && npm run build
```

## البنية

```
backend/app/     api · core (events, llm, config, deps) · graph (nodes, heuristics, workflow, state)
                 memory (embeddings, store) · services (runner, report) · tools (github, log_parser)
frontend/src/    components (IncidentInput, LiveTrace, RcaReportCard, ui) · lib · types · App.tsx
docs/            ARCHITECTURE.md · api.http · PUBLISHING.md
.github/         workflows/ci.yml · ISSUE_TEMPLATE · pull_request_template · dependabot.yml
```

## القيود الحالية

- الحالة كلها داخل عملية واحدة (checkpointer في الذاكرة، registry، TraceHub). التوسّع أفقياً يتطلب
  `langgraph-checkpoint-postgres` + Redis pub/sub، والواجهات جاهزة للاستبدال.
- لا توجد مصادقة مدمجة — ضعه خلف SSO/reverse proxy (انظر [`SECURITY.md`](SECURITY.md)).
- مسودة الـ Patch هيكل أولي لحالات `null_reference` فقط، وبقية الحالات تعلن صراحةً عدم وجود diff
  تلقائي؛ وهي للمراجعة البشرية ولا تُطبَّق تلقائياً.
- دعم الـ Parser يغطي Python/JS/Java/Go مع مسار احتياطي عام.

## الرخصة

[MIT](LICENSE) © TriageGraph contributors.

</div>

