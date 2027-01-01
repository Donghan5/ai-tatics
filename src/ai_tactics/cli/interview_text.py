"""English and Korean wording for the interactive setup screens."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ai_tactics.domain.handoff import HandoffOutcome
from ai_tactics.domain.interview import Question, QuestionKind


@dataclass(frozen=True)
class SetupText:
    """All wording shown during interactive setup in one language."""

    language: str
    intro: str
    example: str
    default_marker: str
    enter_skips: str
    enter_keeps: str
    yes_no_hint: str
    no_limit_hint: str
    yes: str
    no: str
    no_limit: str
    skipped: str
    review_title: str
    review_help: str
    review_retry: str
    unknown_edit: str
    pick_number: str
    answers_conflict: str
    invalid_answers: dict[QuestionKind, str]
    mode_menu: str
    mode_retry: str
    check_intro: str
    check_suggestion: str
    save_title: str
    save_overwrites: str
    save_prompt: str
    save_retry: str
    file_purposes: dict[str, str]
    file_statuses: dict[str, str]
    saved: str
    handoff_steps: str
    guide_kept: str
    orchestration_steps: str
    launch_question: str
    launch_later: str
    launch_opening: str
    launch_outcomes: dict[HandoffOutcome, str]
    integrate_step: str


ENGLISH = SetupText(
    language="en",
    intro=(
        "\nA few questions about your project. Not sure? Just press Enter.\n"
        "Answer in your own words. You can review everything at the end.\n"
        "Other commands: :back, :skip, :review, :quit (saves your progress)"
    ),
    example="Example: {}",
    default_marker="<- Enter",
    enter_skips="Enter = skip",
    enter_keeps="Enter = {}",
    yes_no_hint="Type y or n",
    no_limit_hint="Type a number, or 'none' for no limit",
    yes="yes",
    no="no",
    no_limit="no limit",
    skipped="(skipped)",
    review_title="\n--- Your answers ---",
    review_help="Press Enter to accept, type 'edit 3' to change an answer, or 'quit' to save and stop.",
    review_retry="Press Enter to accept, or type 'edit <number>' or 'quit'.",
    unknown_edit="Unknown choice '{}'. Use a number from the list.",
    pick_number="Please pick a number from 1 to {}.",
    answers_conflict="These answers do not work together: {}",
    invalid_answers={},
    mode_menu=(
        "How would you like to set up? (Not sure? Choose 2.)\n"
        "  1) Use recommended settings, no questions\n"
        "  2) Answer a few plain-language questions\n"
        "  3) Reuse settings you saved earlier\n"
        "  4) Same questions as 2, for filling in by hand"
    ),
    mode_retry="Please enter 1, 2, 3, or 4.",
    check_intro="Which command tests this project? (Example: npm test)",
    check_suggestion="Enter = {}",
    save_title="\nReady to save:",
    save_overwrites="Warning: this replaces changes made by hand in: {}",
    save_prompt="Save? (y = yes, n = no, d = show the rules first)> ",
    save_retry="Please type y, n, or d.",
    file_purposes={
        ".tactics/harness.md": "the rules your AI will follow",
        ".tactics/profile.json": "your answers",
        ".tactics/manifest.json": "change tracking",
        "orchestrator.toml": "settings for several AIs working together",
    },
    file_statuses={"create": "new", "update": "updated", "delete": "removed"},
    saved="\nSaved.",
    handoff_steps=(
        "\nNext steps\n"
        "  1. Open your AI coding tool (Claude Code, Codex, ...) in this folder.\n"
        "  2. Paste this sentence:\n\n"
        "       Run `orch handoff` and follow its instructions.\n\n"
        "  3. When it finishes, check the result:  orch validate\n"
        "  4. Make your AI read the rules every time:  orch integrate claude\n"
        "     (Not using Claude? Replace it with codex or gemini.)"
    ),
    guide_kept="The project guide your AI wrote was kept. Nothing else to do.",
    orchestration_steps=(
        "\nTo use several AIs together\n"
        "  1. Check the test command and folders in orchestrator.toml, then commit it with .tactics/.\n"
        "  2. Choose your AI:  orch roster init --tool claude"
    ),
    launch_question=(
        "\nOpen your AI now and let it finish the rules for this project?\n"
        "It will read your project and use your AI plan or credits."
    ),
    launch_later="Later",
    launch_opening="\nOpening {}. Close it when it is finished to come back here.\n",
    launch_outcomes={
        HandoffOutcome.COMPLETED: "\nDone. Your AI finished .tactics/harness.md.",
        HandoffOutcome.NOT_WRITTEN: "\nYour AI has not written the project guide yet. You can continue any time:",
        HandoffOutcome.RULES_CHANGED: (
            "\nYour AI changed the rules at the top of .tactics/harness.md, which should stay as they were.\n"
            "Ask it to restore them. To see the original:  orch regenerate --offline --dry-run"
        ),
    },
    integrate_step="\nLast step: make your AI read the rules every time:\n  orch integrate {}",
)

KOREAN = SetupText(
    language="ko",
    intro=(
        "\n프로젝트에 대해 몇 가지만 여쭤볼게요. 잘 모르겠으면 Enter만 누르세요.\n"
        "편하게 쓰시면 됩니다. 마지막에 한 번에 확인하고 고칠 수 있어요.\n"
        "다른 명령: :back 이전, :skip 건너뛰기, :review 확인 화면, :quit 저장하고 나가기"
    ),
    example="예: {}",
    default_marker="<- Enter",
    enter_skips="Enter = 건너뛰기",
    enter_keeps="Enter = {}",
    yes_no_hint="y(예) 또는 n(아니요)을 입력하세요",
    no_limit_hint="숫자를 입력하세요. 제한이 없으면 none",
    yes="예",
    no="아니요",
    no_limit="제한 없음",
    skipped="(건너뜀)",
    review_title="\n--- 답변 확인 ---",
    review_help="이대로 좋으면 Enter, 고치려면 'edit 3'처럼 번호를, 저장하고 나가려면 'quit'을 입력하세요.",
    review_retry="Enter를 누르거나 'edit 번호' 또는 'quit'을 입력하세요.",
    unknown_edit="'{}' 항목을 찾을 수 없어요. 목록의 번호를 입력하세요.",
    pick_number="1부터 {} 사이의 번호를 입력하세요.",
    answers_conflict="함께 쓸 수 없는 답변이 있어요: {}",
    invalid_answers={
        QuestionKind.SINGLE_CHOICE: "목록에 있는 번호를 입력하세요.",
        QuestionKind.BOOLEAN: "y 또는 n을 입력하세요.",
        QuestionKind.INTEGER: "허용 범위의 숫자를 입력하세요 ({}~{}).",
        QuestionKind.TEXT: "너무 길거나, 비밀 키 또는 개인 폴더 경로가 들어 있어요. 빼고 다시 입력하세요.",
    },
    mode_menu=(
        "어떻게 설정할까요? (잘 모르겠으면 2번)\n"
        "  1) 질문 없이 추천 설정 사용\n"
        "  2) 쉬운 질문 몇 개에 답하기\n"
        "  3) 전에 저장한 설정 다시 쓰기\n"
        "  4) 2번과 같은 질문을 직접 채우기"
    ),
    mode_retry="1, 2, 3, 4 중에서 입력하세요.",
    check_intro="이 프로젝트를 테스트하는 명령은 무엇인가요? (예: npm test)",
    check_suggestion="Enter = {}",
    save_title="\n이렇게 저장할게요:",
    save_overwrites="주의: 직접 고친 내용이 사라집니다: {}",
    save_prompt="저장할까요? (y = 예, n = 아니요, d = 규칙 먼저 보기)> ",
    save_retry="y, n, d 중에서 입력하세요.",
    file_purposes={
        ".tactics/harness.md": "AI가 따를 규칙",
        ".tactics/profile.json": "방금 답한 내용",
        ".tactics/manifest.json": "변경 추적용",
        "orchestrator.toml": "여러 AI를 함께 쓰는 설정",
    },
    file_statuses={"create": "새로 만듦", "update": "수정", "delete": "삭제"},
    saved="\n저장했습니다.",
    handoff_steps=(
        "\n다음 단계\n"
        "  1. 이 폴더에서 평소 쓰는 AI 코딩 도구(Claude Code, Codex 등)를 여세요.\n"
        "  2. 아래 문장을 붙여 넣으세요.\n\n"
        "       `orch handoff`를 실행하고 나온 안내대로 진행해줘.\n\n"
        "  3. 끝나면 결과를 확인하세요:  orch validate\n"
        "  4. AI가 매번 규칙을 읽게 하세요:  orch integrate claude\n"
        "     (Claude가 아니면 codex 또는 gemini로 바꾸세요.)"
    ),
    guide_kept="AI가 작성한 프로젝트 안내는 그대로 두었습니다. 더 할 일은 없어요.",
    orchestration_steps=(
        "\n여러 AI를 함께 쓰려면\n"
        "  1. orchestrator.toml의 테스트 명령과 폴더를 확인하고 .tactics/와 함께 커밋하세요.\n"
        "  2. 사용할 AI를 고르세요:  orch roster init --tool claude"
    ),
    launch_question=(
        "\n지금 AI를 열어서 이 프로젝트의 규칙을 마저 작성하게 할까요?\n"
        "AI가 프로젝트를 읽으며, 사용 중인 요금제나 크레딧을 씁니다."
    ),
    launch_later="나중에 하기",
    launch_opening="\n{} 여는 중... 작업이 끝나면 닫고 이 화면으로 돌아오세요.\n",
    launch_outcomes={
        HandoffOutcome.COMPLETED: "\n완료! AI가 .tactics/harness.md를 작성했습니다.",
        HandoffOutcome.NOT_WRITTEN: "\nAI가 아직 프로젝트 안내를 작성하지 않았어요. 언제든 이어서 할 수 있습니다.",
        HandoffOutcome.RULES_CHANGED: (
            "\nAI가 .tactics/harness.md 위쪽의 규칙을 바꿨어요. 이 부분은 그대로 있어야 합니다.\n"
            "AI에게 되돌려 달라고 하세요. 원래 내용 보기:  orch regenerate --offline --dry-run"
        ),
    },
    integrate_step="\n마지막으로, AI가 매번 규칙을 읽게 하세요:\n  orch integrate {}",
)

SETUP_TEXTS: dict[str, SetupText] = {text.language: text for text in (ENGLISH, KOREAN)}

# Question id -> (prompt, choice labels, example)
KOREAN_QUESTIONS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "ctx.purpose": ("어떤 프로젝트인가요?", (), "작은 미용실을 위한 예약 사이트"),
    "ctx.pitfalls": ("AI가 이 프로젝트에서 자주 하는 실수가 있나요?", (), "시키지 않은 파일까지 고쳐요"),
    "ctx.sensitive": ("AI가 고치기 전에 꼭 물어봐야 하는 부분이 있나요?", (), "결제, 로그인, 고객 정보"),
    "ctx.done": ("작업이 끝났다는 건 어떻게 확인하나요?", (), "오류 없이 실행되고 화면에서 바뀐 게 보여요"),
    "phil.priority": (
        "가장 중요한 것은 무엇인가요?",
        ("나중에 고치기 쉬운 것", "빨리 돌아가게 만드는 것", "고장 나지 않는 것", "만들면서 배우는 것",
         "깔끔하고 완성도 높은 코드", "골고루", "기타 (직접 적을게요)"), ""),
    "phil.custom": ("중요하게 생각하는 것을 쉼표로 구분해 적어 주세요.", (), "접근성, 모바일 속도"),
    "code.testing": (
        "AI가 바꾼 내용에 자동 테스트도 작성할까요?", ("항상 작성", "필요할 때만", "요청할 때만"), ""),
    "perm.deps": ("AI가 묻지 않고 새 패키지를 설치해도 되나요?", (), ""),
    "perm.push": ("AI가 묻지 않고 코드를 업로드(git push)해도 되나요?", (), ""),
    "comm.user_lang": ("AI가 어떤 언어로 대화할까요?", (), "ko, en, ja"),
    "comm.depth": (
        "AI가 얼마나 자세히 설명할까요?", ("핵심만", "주요 결정까지", "처음이라 하나씩 자세히"), ""),
    "wf.orch": ("여러 AI가 서로의 작업을 확인하게 할까요? (고급 기능, 나중에 추가할 수 있어요)", (), ""),
    "wf.formation": (
        "AI 리뷰어 몇 명이 변경 내용을 확인할까요?",
        ("두 명이 따로따로 (가장 안전)", "한 명 (AI 호출이 적음)", "없음, 자동 테스트만"), ""),
    "phil.strictness": (
        "AI가 규칙을 얼마나 엄격하게 지킬까요?", ("보통", "예외가 필요하면 먼저 묻기", "참고만 하기"), ""),
    "code.max_fn": ("함수 하나는 최대 몇 줄까지 허용할까요?", (), ""),
    "code.max_params": ("함수 하나의 매개변수는 최대 몇 개까지 허용할까요?", (), ""),
    "code.types": ("타입 표기는 어떻게 할까요?", ("주변 코드에 맞춰서", "항상", "AI가 판단", "규칙 없음"), ""),
    "arch.style": (
        "코드를 어떤 구조로 정리할까요?",
        ("지금 구조 유지", "클린 아키텍처", "헥사고날 (포트와 어댑터)", "계층형", "모듈형 모놀리스", "기타"), ""),
    "arch.dep": ("의존성 방향은 어떻게 할까요?", ("안쪽, 핵심 로직 방향", "아래쪽 계층 방향", "규칙 없음"), ""),
    "wf.fix": ("실패한 변경을 AI가 몇 번까지 다시 시도할까요?", (), ""),
    "wf.dbg": ("테스트가 계속 실패하면 디버깅 전용 AI를 부를까요?", (), ""),
    "perm.env": ("AI가 환경 설정(.env) 파일을 바꿔도 되나요?", (), ""),
    "comm.learning": ("AI가 작업하면서 낯선 개념도 가르쳐 줄까요?", (), ""),
}


def localize_question(question: Question, text: SetupText) -> Question:
    """Return the question with its wording in the selected language."""
    if text.language != "ko":
        return question
    prompt, labels, example = KOREAN_QUESTIONS[question.qid]
    return replace(question, prompt=prompt, choice_labels=labels, example=example)


def describe_answer(question: Question, value: object, text: SetupText) -> str:
    """Return the user-facing wording for a stored answer."""
    if question.kind == QuestionKind.BOOLEAN:
        return text.yes if value else text.no
    if question.choice_labels and value in question.choices:
        return question.choice_labels[question.choices.index(value)]
    if value is None:
        return text.no_limit
    shown = ", ".join(str(item) for item in value) if isinstance(value, (list, tuple)) else str(value)
    return shown or text.skipped


def describe_invalid_answer(question: Question, detail: str, text: SetupText) -> str:
    """Return a localized correction hint, falling back to the original detail."""
    hint = text.invalid_answers.get(question.kind)
    return hint.format(question.min_val, question.max_val) if hint else detail
