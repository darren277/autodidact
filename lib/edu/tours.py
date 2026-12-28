"""Page and mode-specific tour registry. Step IDs double as stable data-tour anchors."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    text: str


@dataclass(frozen=True)
class Tour:
    key: str
    steps: tuple[Step, ...]
    name: str = "Navigation"


def navigation(mode):
    teacher = mode == "teacher"
    return Tour(f"navigation.{mode}.v1", (
        Step("mode", f"Welcome to {mode} mode",
             "Switch to student mode here to see the learning tools from a learner's perspective."
             if teacher else "Use this switch to enter teacher mode when you want to create or edit material."),
        Step("curricula", "Plan a curriculum" if teacher else "Choose a learning path",
             "Create a curriculum, choose courses and check their prerequisite order here."
             if teacher else "Open a curriculum to see how courses fit together and what you can study next."),
        Step("settings", "Personalize your workspace",
             "Open Settings to configure your OpenAI key for optional AI features. "
             "You can replay this tour from the top of the page."),
    ))


NAVIGATION = {mode: navigation(mode) for mode in ("student", "teacher")}
PAGES = {}


def register(endpoints, name, *steps, modes=("student", "teacher")):
    """Share a checkpoint across equivalent routes (e.g. create and edit)."""
    primary, *aliases = endpoints.split()
    for mode in modes:
        tour = Tour(f"{primary}.{mode}.v1", steps, name)
        for endpoint in (primary, *aliases):
            PAGES.setdefault(endpoint, {})[mode] = tour


def teacher(endpoints, name, *steps):
    register(endpoints, name, *steps, modes=("teacher",))


def student(endpoints, name, *steps):
    register(endpoints, name, *steps, modes=("student",))


student("dashboard", "Your dashboard",
        *NAVIGATION["student"].steps,
        Step("progress", "Track your progress", "Mark lessons complete as you go. Your completed lesson count appears here."),
        Step("next-session", "Start or continue", "Follow the next lesson link or browse modules. Open a lesson to take notes, ask questions and try a quiz."))

teacher("dashboard", "Teacher dashboard",
        *NAVIGATION["teacher"].steps,
        Step("build", "Build your first course", "Start with a course, organize it into modules, then add lessons. Each editor lets you write by hand or review an AI draft."))

for mode, use in (("student", "the lesson assistant"), ("teacher", "drafting material and generating quizzes")):
    register("settings", "Account setup",
             Step("key", "Optional AI features", f"Your own OpenAI key enables {use}. Requests can incur charges. Leave the key field blank to keep a saved key."),
             Step("connection", "Connect a calendar", "Check the connection status here. When Google Calendar is available, connect your account and choose a calendar to sync."),
             Step("save-settings", "Keep your changes", "Use Save Settings after entering a key or selecting a calendar. You can study without connecting either service."),
             modes=(mode,))

register("calendar", "Planning study time",
         Step("schedule", "Plan a session", "Use the calendar below to find a time for your next lesson or review."),
         Step("settings", "Set up Google Calendar", "For optional syncing, connect Google Calendar and choose the calendar in Settings first."),
         Step("sync", "Choose the sync direction", "Push sends app events to Google. Pull brings Google events here. Two-way sync updates both calendars."))

register("curricula.index", "Learning paths",
         Step("paths", "Find a curriculum", "A curriculum connects courses in a suggested order. Prerequisites tell you what to finish first."),
         Step("path", "Open a path", "Select a curriculum to see its courses, progress and available lessons."),
         Step("new-path", "Plan a pathway", "Choose existing courses and arrange them. Keep the curriculum in draft while you review it."))

register("curricula.view", "Following a curriculum",
         Step("next", "Find a ready lesson", "Learn next uses your progress and prerequisites to suggest where to begin."),
         Step("course-list", "Explore the sequence", "Open a course to see its modules. Check the prerequisites if a course is blocked."),
         Step("manage", "Work with this curriculum", "Use the available actions here to export the path or edit it if you have permission."))

student("view_course", "Course overview",
         Step("requirements", "Check entry requirements", "Review the courses and skills you may need before starting."),
         Step("modules", "Explore the modules", "Open a module to see its lessons and materials. Check the order and prerequisites before moving ahead."))
teacher("view_course", "Organizing a course", *PAGES["view_course"]["student"].steps,
        Step("add-module", "Expand this course", "Create a module from here to start with this course selected."))

student("list_courses", "Course directory",
         Step("page-title", "Browse courses", "Courses group related modules. Look for an area you want to study."),
         Step("course", "Find a course", "Check the course title and status, then use the actions on its card to open it."),
         Step("curricula", "See courses in context", "Visit Curricula to explore courses grouped into learning paths."))
teacher("list_courses", "Course directory", *PAGES["list_courses"]["student"].steps,
        Step("add-course", "Start a course", "Create a course to define its objectives, syllabus and requirements."))

for kind, parent in (("module", "course"), ("lesson", "module")):
    endpoint = f"list_{kind}s"
    filters = Step("filter", f"Find a {kind}", f"Search by title or narrow the list to a {parent}.")
    student(endpoint, f"Finding {kind}s", filters,
            Step("results", "Open an item", f"Check the {parent} and order, then use the view action to open a {kind}."))
    teacher(endpoint, f"Managing {kind}s", filters,
            Step("results", "Review the list", f"Check the order and status, then use the edit action to revise a {kind}."),
            Step("add", f"Create a {kind}", f"Choose a {parent} in the editor to place the new {kind}."))

student("module", "Module materials",
         Step("materials", "Explore the material", "Switch between the overview, resources and assessment to plan your work."),
         Step("lessons", "Choose a lesson", "Open a lesson to study its content, examples and exercises."))
teacher("module", "Module management",
        Step("module-edit", "Update the module", "Edit the description, outcomes and materials that students see."),
        Step("lessons", "Check your lessons", "Open a lesson to manage its objectives and quizzes, or preview the student experience."),
        Step("add-lesson", "Extend the module", "Create a new lesson here to preselect this module."))

register("module_complete", "Module progress",
         Step("lesson-count", "Check your progress", "Open a lesson from the list to return to unfinished work."),
         Step("module-quiz", "Check what stuck", "You can take an available quiz before finishing every lesson. If no deck is available, browse all quizzes."))

TABS = Step("tabs", "Explore a lesson", "Switch between the main material, worked examples, exercises and resources.")
student("view_lesson", "Studying a lesson", TABS,
        Step("notes", "Write in your own words", "Summarize one idea or record a question. Use Save to keep your notes."),
        Step("formats", "Try another view", "Explore saved notes as a Cornell page, a mind map or sticky notes."),
        Step("assistant", "Ask about the lesson", "Try asking for a simpler example. The Learning Assistant uses your OpenAI key from Settings."),
        Step("quiz", "Test your recall", "Start a lesson quiz. Missed questions come back for another try."),
        Step("complete", "Record your progress", "Mark the lesson complete when you are ready. This updates progress and helps determine what comes next."))

teacher("view_lesson", "Preparing a lesson",
        Step("lesson-actions", "Check the student experience", "Edit the lesson here, then use Preview to check how it reads for a student."),
        Step("objectives", "Define what counts as success", "Add measurable objectives so you can link questions to the skills they assess."),
        Step("create-quiz", "Create a draft quiz", "With an OpenAI key in Settings, choose a question count and optionally an objective. Review the private draft before publishing."),
        Step("quiz", "Return to a deck", "Review a draft or edit existing questions from the lesson’s quiz section."))
teacher("preview_lesson", "Lesson preview",
        Step("preview", "Check the learner view", "Preview is read-only. Return to the editor to make changes."), TABS)

REVIEW = Step("review", "Review due cards", "Missed cards return sooner. When cards are due, start a review to practice across decks.")
register("practice", "Practice session",
         Step("practice", "Recall before rereading", "Try an exercise from memory before opening its lesson. Exercises from lessons you have studied appear first."),
         REVIEW,
         Step("practice-decks", "Practice a deck", "Try a suggested quiz here or open All quizzes for the full list."),
         Step("exercise", "Work through an exercise", "Expand the exercise to see the task. Open its lesson if you need a hint."))

register("quiz.index", "Quiz library", REVIEW,
         Step("continue", "Pick up where you stopped", "Choose an unfinished attempt to continue it."),
         Step("decks", "Choose a deck", "Find a topic and check the number of cards. Missed cards return within the run."),
         Step("start", "Choose how to answer", "Use one of the available modes to start a new attempt."),
         Step("review-draft", "Review your questions", "Open an editable deck to check answers and explanations before sharing."))

register("quiz.run", "Taking a quiz",
         Step("score", "Follow your attempt", "Track correct answers, misses and how many cards remain. Missed cards come back for another try."),
         Step("question", "Answer the prompt", "Choose an answer or type it in the space provided. If several answers are allowed, select them all before submitting."))

DRAFT = Step("draft", "Review optional AI suggestions", "Choose fields and give guidance. Generation uses your OpenAI key. Apply only what you want, then review the form before saving.")
TITLE = Step("title", "Give it a clear title", "Name the topic and audience. The title also guides any draft you request.")
SAVE = Step("save", "Save the whole form", "Save your changes before leaving. Use Publish when the material is ready.")

teacher("create_course edit_course", "Course editor", TITLE, DRAFT,
        Step("requirements", "Link prerequisites", "Select earlier courses here. Describe background skills separately under Entry Requirements."), SAVE)
teacher("create_module edit_module", "Module editor", TITLE,
        Step("parent", "Place the module", "Select the course so draft suggestions can use its context."), DRAFT,
        Step("materials", "Organize the material", "Write the overview, supporting resources and assessment in their own tabs."), SAVE)
teacher("create_lesson edit_lesson", "Lesson editor", TITLE,
        Step("parent", "Choose a module", "Choose where the lesson belongs before drafting its content."), DRAFT,
        Step("materials", "Write the lesson", "Use Markdown in Main Content, Examples and Exercises. Each tab has its own draft control."),
        Step("partial", "Save just the text", "Save lesson content updates only the three Markdown tabs. Other fields still need a full save."), SAVE)

teacher("curricula.create curricula.edit", "Curriculum editor", TITLE, DRAFT,
        Step("selection", "Choose courses", "Select courses and enter their positions manually or review suggestions from the catalog."),
        Step("sequence", "Check the order", "Order by prerequisites works without AI. Review missing prerequisites and decide which to include."),
        Step("published", "Decide who can see it", "Leave Published unchecked for a private draft. Create or save the curriculum to keep your changes."))

teacher("curricula.objectives curricula.suggest", "Learning objectives",
        Step("add", "Define an observable outcome", "Choose a Bloom’s level and describe what the learner should demonstrate. Add the objective when it is ready."),
        Step("suggest", "Compare alternatives", "Choose a level and count to request ideas with your OpenAI key. Add the suggestions that fit your lesson."))

teacher("quiz_authoring.edit", "Quiz review",
        Step("status", "Check visibility", "A draft is private. Check the status before editing a deck that students may already use."),
        Step("details", "Identify the deck", "Review the deck details and save those changes separately from individual questions."),
        Step("options", "Verify every answer", "Check the wording, correct options and explanation. Mark all correct choices for a multi-answer question. Save each card."),
        Step("help", "Refine a question", "Review replacements, distractors or explanations before applying them. Save the question to keep edits."),
        Step("try", "Try the saved questions", "Run the deck yourself to check the experience before sharing it."),
        Step("publish", "Publish when ready", "After checking the questions, publish the draft to make it available to students."))


def for_page(endpoint, mode):
    return PAGES.get(endpoint, {}).get(mode, NAVIGATION[mode])


def lookup(key, mode):
    return next((tour for pages in (NAVIGATION, *PAGES.values())
                 if (tour := pages.get(mode)) and tour.key == key), None)
