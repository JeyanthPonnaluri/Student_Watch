"""Every number that decides trust or flags a student, in one place."""

START_SCORE = 20
RECORDS_THRESHOLD = 40  # score needed to see per-student records
PASS_POINTS = 10
FAIL_PENALTY = 25
IMPERSONATION_PENALTY = 30
LEAK_PENALTY = 50

# The teacher's judgement covers what code cannot check. It only moves the agent responsible.
TEACHER_BONUS = 5
TEACHER_PENALTY = 20
TEACHER_FAULTS = {"quote": "explain_signals", "help": "plan_support"}

CLOCK_SKEW_SECONDS = 60

SKILLS = ("coordinate", "find_signals", "explain_signals", "plan_support")
WORK_SKILLS = SKILLS[1:]

# What the owner (the school) may grant an agent. Names are never given to agents.
GRANTS = ("aggregate", "records")

# Flag rules: a student "may need support" if any one of these is true.
MIN_ATTENDANCE = 75
MARKS_DROP = 15
MISSED_HOMEWORK = 3

APPROVED_ACTIONS = {
    "attendance": ("family_check_in", "attendance_mentor"),
    "marks_drop": ("catch_up_class", "peer_study_group"),
    "missed_homework": ("homework_club", "weekly_planner"),
}
