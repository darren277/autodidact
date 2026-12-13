# Integrations

## OpenProject

Import an OpenProject project (with its subprojects) as a curriculum: modules, lessons, learning
objectives, exams as draft quizzes, and prerequisites from work package relations. See
[Curricula → OpenProject](../CURRICULA.md#openproject).

```shell
OPENPROJECT_URL=https://op.example.com
OPENPROJECT_API_KEY=<an API token: My account → Access tokens → API>
uv run python manage.py import_openproject <project id or identifier> --dry-run
```

Planned: a per-user connection (URL and token stored encrypted, like the OpenAI key) and an
"Import from OpenProject" page with a preview. For now it's an admin command using the
environment variables.
