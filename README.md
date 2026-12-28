# Autodidact

You are the teacher and the student.

An LLM-enriched learning platform for designing lesson plans for others or for yourself. Built with Python, Flask, and OpenAI's GPT models.

## A Note About Educational Principles

An important foundational goal for this project is to encourage critical thinking, metacognition, and epistemic humility.

Self-directed learning, especially with the aid of LLM tools, where they are known for "hallucinating" as a direct side effect of how token prediction works, requires extra care to ensure one does not succumb to overconfidence or confirmation bias.

Before contributing to this project, it is important to have some understanding of the following principles:
* [Epistemic Cognition](https://en.wikipedia.org/wiki/Epistemic_cognition).
* [Metacognition](https://en.wikipedia.org/wiki/Metacognition).
* [Dunning-Kruger Effect](https://en.wikipedia.org/wiki/Dunning%E2%80%93Kruger_effect).

### General Learning Theory

Learning theory and cognitive psychology are fundamental to building an effective educational platform.

The automated learning objective generator, for example, uses [Bloom's Taxonomy](https://en.wikipedia.org/wiki/Bloom%27s_taxonomy) to help define learning objectives for measuring different levels of understanding.

I hope to add more educational theory to the knowledge base in this project over time so that future features are aligned with them in mind.

## 🚀 Quick Start

### Prerequisites
- [uv](https://docs.astral.sh/uv/) (manages Python 3.12+ and dependencies)
- Docker (for local Postgres and Redis)
- OpenAI API key: optional, each user adds their own on the Settings page

### Installation

```bash
git clone https://github.com/darren277/autodidact.git
cd autodidact
docker compose up -d                     # Postgres (5436) + Redis (6380)
cp env.example .env                      # set FLASK_APP_SECRET, MASTER_ENCRYPTION_KEY
uv sync
uv run python manage.py upgrade_db        # create/migrate the schema
uv run python manage.py seed_data        # optional sample data
uv run python manage.py import_decks     # optional sample quiz decks
uv run python manage.py import_curriculum curricula/anthropology_intro.json  # optional sample curriculum
make dev                                 # or: uv run python wsgi.py
```

Visit http://localhost:5055 and use **Continue as dev user** (`ENABLE_DEV_LOGIN=True`), or
set up Google sign-in: see the [Setup Guide](./docs/SETUP.md#signing-in).

## 📚 Documentation

- **[Setup Guide](./docs/SETUP.md)** - Detailed setup instructions
- **[Deployment Guide](./docs/DEPLOYMENT.md)** - Production deployment (Kubernetes, Docker, etc.)
- **[Environment Variables](./docs/ENVIRONMENT_VARIABLES.md)** - Complete environment variable reference
- **[Database Migration](./docs/DATABASE_MIGRATION_SUMMARY.md)** - Database schema and migration details
- **[Encryption Guide](./docs/ENCRYPTION_README.md)** - Security and encryption implementation
- **[Quizzes](./docs/QUIZZES.md)** - Quiz decks, deck file format and import
- **[Curricula](./docs/CURRICULA.md)** - Curricula, syllabi, learning objectives (Bloom's levels) and prerequisite graphs

## 🏗️ Architecture

### Core Components
- **Flask Web Application** - Main web interface
- **PostgreSQL Database** - Data persistence
- **Redis** - Caching and session management
- **OpenAI Responses API** - AI learning assistant (default model `gpt-6-luna`, user-supplied API keys)
- **Flask-Login + Authlib** - Sign-in with Google (OpenID Connect), plus a dev login for local use

### Key Features
- **Course Management** - Create and organize learning content
- **AI Assistant** - Interactive learning companion
- **Note Taking** - Multiple note formats (Cornell, Mind Map, etc.)
- **Progress Tracking** - Monitor learning progress
- **Media Integration** - Support for videos and annotations

## 🛠️ Development

### Project Structure
```
autodidact/
├── lib/                    # Core application logic
│   ├── assistant/         # AI assistant functionality
│   ├── apis/             # External API integrations
│   └── tools/            # Utility tools
├── models/               # Database models
├── routes/               # Flask routes and endpoints
├── templates/            # HTML templates
├── static/              # CSS, JS, and media files
├── k8s/                 # Kubernetes deployment files
└── tests/               # Test suite
```

### Available Commands

#### Development
```bash
make dev        # Flask dev server via uv
make w          # Run with Waitress (Windows-friendly)
make g          # Run with Gunicorn
python main.py  # Run directly with Flask
```

#### Database Management
```bash
uv run python manage.py upgrade_db       # Apply schema migrations (create_tables is an alias)
uv run flask --app main db migrate -m "..."  # Generate a migration after changing models
uv run python manage.py drop_tables      # Drop all tables
uv run python manage.py seed_data        # Add sample data
uv run python manage.py show_tables      # Display table contents
```

#### Course, module and lesson editors

Run `uv run python manage.py upgrade_db` before opening the editors. Migration
0008 adds module difficulty, tags and the file storage table. Images and
attachments are stored in PostgreSQL with a 10 MiB limit per file. Include
these files when sizing database storage and backups.

In Teacher mode, save a course, open it and use **Add Module**. Save the module
before creating a lesson from it. The parent is preselected at each step.
**Save** keeps the current publication status. **Publish** sets the published
flag. These flags alone do not restrict access to drafts. The lesson editor's
**Save lesson content** shortcut only saves the three Markdown tabs. Use the
full form to save metadata, relationships and uploads. Once a lesson is saved,
**Edit objectives** opens the dedicated objective editor.

Detach a lesson to make it available in another module's unassigned lesson
picker, or change its module directly in the lesson editor. Detaching preserves
the lesson and its progress. A module must be empty before it can be deleted
through the editor.

#### Guided tours

Run `uv run python manage.py upgrade_db` to install migration 0009 before
opening signed-in pages. Each account gets a separate dashboard invitation in
student and teacher mode. Choose **Start tour** to explore navigation, or
**Skip tour** to dismiss the invitation. **Pause** or Escape keeps the current
step. Use **Resume tour** or **Replay tour** at the top of the page. Left and
right arrows navigate steps, and Tab moves between controls.

The dashboard tours introduce the tools for each mode. Contextual invitations
then appear on the pages you visit. Students can explore curricula, course and
module navigation, lesson notes and alternate views, the assistant, completion,
practice, spaced review and quiz attempts. Teachers can walk through editors,
curriculum sequencing, objectives, lesson preview and quiz generation, review
and publication. Both modes include Settings and Calendar. Each walkthrough
only highlights controls. It never submits a form, starts a sync, generates
content or answers a quiz question.

Create and edit routes for the same editor share a checkpoint. Progress is
specific to the workflow and mode, so opening another lesson does not restart
a completed lesson tour.

Tour definitions live in `lib/edu/tours.py`. Use `register`, `student` or
`teacher` with Flask endpoints, a title and a stable step ID
for each matching `data-tour` attribute. Missing or hidden anchors are skipped.
Pages without a dedicated tour reuse the navigation tour. The native dialog
and local assets require no CDN. Progress is stored per account and tour key
in `tour_progress`. Changing a key offers a fresh invitation.

#### Planning a curriculum

In Teacher mode, enter a title and choose **Draft curriculum** to draft an
overview or recommend a sequence of existing courses. **Generate draft** sends
the current curriculum text, guidance, selections and course details to OpenAI
using your Settings key. Recommendations use the catalog, including unpublished
courses. Overview-only requests include just the selected courses as context.

**Order by prerequisites** works without AI or an API key. Both workflows keep
your selected courses and put prerequisites first. Review the numbered sequence,
choose any additions and check which prerequisites would remain outside the
curriculum. **Apply selected** updates the form. You can undo the draft or
adjust positions manually before **Create** or **Save**. These tools leave course
records, prerequisite links and publication settings unchanged.

#### Drafting a course with AI

In Teacher mode, enter a course title and choose **Draft course**, or use **Draft**
beside a single field. The course-wide dialog selects empty fields by default.
Select a filled text or hours field to request a replacement. Objectives and entry
requirements always offer additions. Course identifiers, credits, term, publication
status and prerequisite links remain under your control.

**Generate draft** sends the current syllabus, selected prerequisite names and
optional guidance to OpenAI using your own key from Settings. Existing courses
also include up to 40 module titles in order and up to 10 visible curriculum titles.
Each generation can incur charges. Review the suggestions, deselect anything you
want to skip, then choose **Apply selected**. **Change options** lets you revise
your guidance and generate again. **Undo draft** reverses the last application
for fields you have not edited since. Save the form normally to keep your changes.

#### Drafting a module with AI

In Teacher mode, enter a module title and select the course it belongs to.
Choose **Draft module** or use **Draft** beside Description, Learning Outcomes,
Overview, Resources or Assessment. Review and undo work the same way as for
courses. Learning outcomes are offered as individual additions. Check suggested
resources before sharing them with learners.

Generation uses the current form values, including difficulty, order, tags,
selected prerequisites, related modules and lesson titles after pending additions
and removals. It also sends the selected course's syllabus context and up to 20
nearby module titles and positions. Switching courses updates this context before
you save. Uploads and lesson bodies are excluded. Only the regular form submission
changes the module or its relationships.

#### Drafting a lesson with AI

In Teacher mode, choose a module and enter a title. **Draft lesson** can suggest
an overview, main content, worked examples, exercises and estimated duration.
Use **Draft** beside any field for a narrower request. Review the Markdown and
any existing video links before applying replacements. Duration is estimated in
whole minutes and applied to hours and minutes together. The untouched 30-minute
default on a new lesson is selected for estimation. Existing or edited times
are kept unless selected.

Suggestions use current editor text, difficulty, order, tags, prerequisite and
related lesson titles, the selected module and its course, up to 12 nearby lesson
titles and up to 12 saved learning objectives with Bloom's levels and acceptance
criteria. Files, personal notes and video notes are excluded. Manage objectives
separately in the objective editor.

**Apply selected** changes the form only. **Save** persists the whole lesson.
On an existing lesson, **Save lesson content** saves only Main Content, Examples
and Exercises. Undo changes the editor, so save again to persist a reversal.

#### Drafting objectives and revising quiz questions

In the lesson's objective editor, select a revised Bloom's level and use
**Draft objective** on a new or existing objective. Choose the statement,
acceptance criteria or estimated minutes. The draft uses the current form and
saved lesson text. Review each suggestion, apply it and save that objective
before editing another. The existing batch suggestion form also lets you edit
a suggested statement before adding it.

Choose an objective when generating a quiz to link the new questions to it.
The [quiz editor guide](docs/QUIZZES.md#generated-quizzes-teacher-mode) covers
individual question replacement, distractors and explanations.

#### Structured generation for authoring

Curriculum, course, module, lesson and quiz drafts and Bloom's objective suggestions use `lib/generation/client.py`.
After checking access, the route obtains the signed-in user's key and the
configured model and reasoning effort through `routes.generation.generation_options`.
Keep credentials, model choice, instructions and schemas on the server.

For a new operation, define a `GenerationTask` alongside its prompt builder.
Use a strict object schema with all properties required and no additional
properties. For partial drafts, `task.for_fields(["overview"])` restricts the
request and accepted reply to those fields without mutating the original task.
Call `generate_json` with the task, prompt and resolved options.
It checks the response status, refusals, JSON, field names and top-level types.
Validate nested items, field constraints and educational rules in the domain
module before returning suggestions. The client never writes to the database.
Catch `GenerationError` at the route boundary to show the user a short message.

Each call uses `store=False`, a 90-second SDK timeout and no automatic retries.
Prompts are limited to 32,000 characters. The shared context helpers allow
24,000 characters of lesson material and 6,000 characters of prior examples.
Output budgets are 2,048 tokens for objectives and single-question replacements,
1,536 for distractors or explanations, 8,192 for lesson drafts or quiz batches,
and 4,096 for curriculum, course or module drafts.
Use a fake Responses client in tests, as in `tests/test_generation_unit.py`.

#### Docker & Kubernetes
```bash
make docker-flask    # Build Docker image
make k8s-deploy      # Deploy to Kubernetes
make k8s-debug       # Debug Kubernetes deployment
```

## 🔧 Configuration

### Required Environment Variables
```bash
# Database
POSTGRES_HOST=localhost
POSTGRES_PORT=5436
POSTGRES_USER=autodidact
POSTGRES_PASS=your_password
POSTGRES_DB=autodidact

# Security
FLASK_APP_SECRET=your-secret-key
MASTER_ENCRYPTION_KEY=your-master-key
```

See [Environment Variables](./docs/ENVIRONMENT_VARIABLES.md) for complete configuration options.

## 🚀 Deployment

### Local Development
```bash
make dev  # Start development server
```

### Docker
```bash
docker build -t autodidact .
docker run -p 5000:5000 --env-file .env autodidact
```

### Kubernetes (Production)
```bash
make k8s-deploy  # Deploy to Kubernetes cluster
```

See [Deployment Guide](./docs/DEPLOYMENT.md) for detailed deployment instructions.

## 🧪 Testing

[GitHub Actions](.github/workflows/tests.yml) runs on pull requests, pushes to
`main` and manual dispatch. The workflow runs tests only. It has read-only repository
access and requires no application secrets. Download the **test-results** artifact
within 14 days for JUnit XML, coverage XML, the combined HTML report and any
browser failure screenshot.

Use Python 3.13, uv and Node 24 to match CI. For unit and JavaScript tests alone:

```bash
uv sync --locked
uv run coverage run -m pytest -m unit
uv run coverage report --fail-under=38
node --test "tests/**/*.test.cjs"
```

**Use a disposable PostgreSQL server for integration and browser tests.** The
test fixture resets the public schema of `autodidact_test` (or `TEST_POSTGRES_DB`).
Migration tests drop and recreate `autodidact_test_scratch`. Set `POSTGRES_HOST`,
`POSTGRES_PORT`, `POSTGRES_USER` and `POSTGRES_PASS` to a test instance whose
user can create databases. CI supplies its own PostgreSQL 17 service.

```bash
# Append to the unit run above to measure combined Python line coverage.
uv run coverage run --append -m pytest -m integration
uv run coverage report --fail-under=80
uv run coverage html

# Install once. On Linux CI also passes --with-deps.
uv run playwright install --only-shell chromium
uv run pytest -m ui

# Run all three Python groups together or target one file.
uv run pytest
uv run pytest tests/test_auth.py
```

The unit gate is evaluated before integration tests can add coverage. Both reports
measure application Python code, excluding scripts, configuration, database setup,
migrations and tests. UI and Node tests run separately from coverage.

The collection hook in `tests/conftest.py` treats tests using the `app` fixture
(directly or indirectly) as integration tests. Mark other database/service tests
with `@pytest.mark.integration` and browser tests with `@pytest.mark.ui`.
Remaining tests are unit tests. Use assertions, since returning a boolean fails CI.

The Chromium tests start a local server with CSRF enabled and block off-site
requests. They cover curriculum drafts, course ordering, publishing and student
navigation, course-to-lesson authoring and uploads, quiz retries and resumption, and timed notes on a paused player.
Review tests answer a deck, move one card's deadline into the past, and check
that the first review answer determines the next interval even after retries.
Run just the review scenarios with `uv run pytest -m ui -k spaced_review`.

The Flask test fixture uses in-memory `fakeredis` with Lua support for quiz locks
and tutor jobs. No local Redis server is needed. Browser failures save screenshots
by test name in `test-results/`. Scripts such as `tests/tts_tests.py` that need
paid services or interactive input remain manual.

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests for new functionality
5. Submit a pull request

## 📄 License

This project is licensed under the MIT License - see the LICENSE file for details.

## 🆘 Support

- **Documentation**: Check the docs folder for detailed guides
- **Issues**: Report bugs and feature requests via GitHub Issues
- **Discussions**: Use GitHub Discussions for questions and ideas

## 🔗 Related Projects

- **OpenProject Integration** - Import courses from OpenProject
- **Google Calendar Integration** - Schedule learning sessions
- **TTS Integration** - Text-to-speech for accessibility

---

**Note**: This is an educational platform designed to enhance self-directed learning through AI assistance. The system supports both individual learners and educators creating content for others.
