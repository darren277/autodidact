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
# Register contextual tours here by Flask endpoint and mode. Shared navigation
# remains available on pages without a dedicated walkthrough.
PAGES = {"dashboard": NAVIGATION}


def for_page(endpoint, mode):
    return PAGES.get(endpoint, {}).get(mode, NAVIGATION[mode])


def lookup(key, mode):
    return next((tour for pages in (NAVIGATION, *PAGES.values())
                 if (tour := pages.get(mode)) and tour.key == key), None)
