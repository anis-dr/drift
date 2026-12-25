"""Run the registered cases in several processes at once.

Each process runs one case after the other and takes the next one when it is
free. Every case makes its own home, so cases share no file. They still share
one thing: Drift looks at every process of this login. The cases in ALONE start
a program that changes the answer for the others, or measure the Mac itself.
They run after all others, one by one. The whole run holds the lock that
scripts/verify-release takes, so no second run changes that.

Another command that starts no Clean and measures nothing, such as the scanner
matrix, may run beside the cases. It has ended before the first case in ALONE.

Nothing of an interrupted run may meet the next one. Every process ends soon
after the run does, with all that it started, and keeps the lock until then.

A long case that repeats one check for many inputs can be split. PARTS says into
how many parts, and the case passes its inputs through mine(). Every part then
runs its share. All parts together have to run each input exactly once, or the
case fails. Without this file each case still runs whole."""
import contextlib
import ctypes
import fcntl
import importlib
import io
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

# Each Drift asks macOS about all programs of the login. With more at once they keep
# each other from an answer, and Drift then refuses. The release gate has the same.
WORKERS = 4
# Cases with simulated programs mostly wait for a terminal.
MORE = 20
# Seconds in which an interrupted case has to clean up.
LEAVE = 15
ALONE = {
    # A process that nobody can identify makes every other Drift unsure.
    "test_guards.Guards.test_a_program_that_was_replaced_while_running_is_still_known",
    # Tools that then count as running for every other home.
    "test_guards.Guards.test_a_tool_inside_an_interpreter_counts_as_running",
    # They measure CPU time and memory.
    "test_performance.Performance.test_a_scan_stays_within_its_work_and_memory",
    "test_performance.Performance.test_the_budgets_notice_each_kind_of_mistake",
    "test_performance.Performance.test_a_scan_that_leaves_something_out_does_not_count",
}
# What these need is made beside the other cases, by the process that runs them
# after all others. They have a prepare() that measures nothing.
PREPARED = {"test_performance"}
# After a merge, these get the program of tests/native/simulated.blood, in which no
# other program of the Mac runs and no file is open. They are about what Drift does
# with a home, a terminal or its records. A case that is not named here asks macOS,
# so a new one is live until somebody has looked at what it needs. Live are above
# all the cases that hold a file open, start another program or press real keys at
# real times. Watch fails a case that is named here and does one of the first two.
SIMULATED = {
    "test_choice.Choices.test_a_smaller_window_leaves_no_second_question",
    "test_choice.Choices.test_an_exclusion_that_is_taken_back_brings_the_items_back",
    "test_choice.Choices.test_clean_now_leaves_system_files_and_never_asks_macos",
    "test_choice.Choices.test_leaving_the_password_prompt_starts_nothing",
    "test_choice.Choices.test_system_files_are_named_counted_and_asked_for_once",
    "test_choice.Choices.test_the_details_name_every_place_and_reason",
    "test_choice.Choices.test_unchanged_exclusions_return_to_the_same_review",
    "test_choice.Docker.test_a_slow_docker_does_not_hold_up_the_question",
    "test_choice.Docker.test_docker_is_never_started_and_programs_get_no_docker",
    "test_choice.Docker.test_its_storage_is_shown_apart_and_only_read",
    "test_choice.Docker.test_leaving_while_docker_is_asked_ends_it_too",
    "test_choice.Docker.test_without_an_answer_only_the_disk_is_named",
    "test_faults.CleanFaults.test_a_name_that_cannot_be_given_back_is_in_doubt_and_ends_the_run",
    "test_faults.CleanFaults.test_a_record_that_cannot_be_saved_stops_what_follows",
    "test_faults.CleanFaults.test_a_refused_removal_keeps_the_file_and_says_so",
    "test_faults.CleanFaults.test_a_write_in_small_parts_is_the_same_write",
    "test_faults.CleanFaults.test_an_end_at_every_step_loses_no_record_and_never_resumes",
    "test_faults.CleanFaults.test_without_a_lock_nothing_starts",
    "test_faults.ItemFaults.test_a_lock_with_a_second_name_is_not_written",
    "test_faults.ItemFaults.test_an_agent_learns_what_is_gone_when_a_record_is_not_saved",
    "test_faults.ItemFaults.test_an_end_at_every_step_of_one_item_leaves_its_exact_place",
    "test_faults.ItemFaults.test_an_item_record_that_cannot_be_saved_stops_the_item",
    "test_faults.ItemFaults.test_purge_says_first_that_its_record_is_behind",
    "test_faults.SettingsFaults.test_a_rule_is_saved_whole_or_not_at_all",
    "test_faults.SettingsFaults.test_every_command_that_saves_a_rule_names_the_lock",
    "test_fuzz.Fuzz.test_a_path_is_taken_as_it_was_typed",
    "test_fuzz.Fuzz.test_answers_from_the_corpus",
    "test_fuzz.Fuzz.test_file_names_from_the_corpus",
    "test_fuzz.Fuzz.test_only_a_return_by_itself_answers_the_question",
    "test_fuzz.Fuzz.test_random_keys_on_every_screen_change_nothing",
    "test_fuzz.Fuzz.test_words_close_to_the_confirmation_are_refused",
    "test_optimize.Optimize.test_a_job_and_a_task_with_similar_names_stay_apart",
    "test_optimize.Optimize.test_a_lock_or_a_record_that_fails_stops_the_rest",
    "test_optimize.Optimize.test_a_refused_or_forgotten_change_is_a_failure",
    "test_optimize.Optimize.test_a_task_can_be_excluded_by_name",
    "test_optimize.Optimize.test_apply_verifies_records_and_withdraws_access",
    "test_optimize.Optimize.test_change_after_review_is_skipped",
    "test_optimize.Optimize.test_checks_report_without_changing",
    "test_optimize.Optimize.test_evidence_lost_after_review_is_reported_as_unknown",
    "test_optimize.Optimize.test_folders_that_cannot_be_read_are_never_healthy",
    "test_optimize.Optimize.test_network_repair_and_unlisted_deletions_are_left_to_the_user",
    "test_optimize.Optimize.test_refusals_and_signals_change_nothing",
    "test_optimize.Optimize.test_rules_added_while_waiting_stop_each_task",
    "test_optimize.Optimize.test_rules_cover_every_file_a_task_may_change",
    "test_optimize.Optimize.test_rules_that_break_during_a_run_stop_the_rest",
    "test_optimize.Optimize.test_uncertain_or_unsafe_state_is_never_ready",
    "test_optimize.Optimize.test_without_administrator_access_the_rest_still_runs",
    "test_other.Other.test_a_folder_that_cannot_be_read_ends_a_cleanup_as_partial",
    "test_other.Other.test_a_script_of_another_project_can_have_the_name_of_an_app",
    "test_other.Other.test_every_app_is_named_before_the_question",
    "test_other.Other.test_exclusion_picker_keeps_one_app",
    "test_other.Other.test_the_preview_says_what_it_takes_from_a_support_folder",
    "test_other.Other.test_unknown_apps_are_cleaned_and_nothing_else",
    "test_overlap.Overlap.test_a_new_file_under_the_old_name_is_not_the_reviewed_one",
    "test_overlap.Overlap.test_a_place_protected_between_two_jobs_stays",
    "test_overlap.Overlap.test_a_run_that_dies_hands_over_its_locks_and_its_record",
    "test_overlap.Overlap.test_a_run_that_dies_while_it_waits_leaves_nothing",
    "test_overlap.Overlap.test_two_confirmed_runs_remove_one_file_once",
    "test_overlap.Overlap.test_two_rules_saved_at_once_are_both_kept",
    "test_places.Places.test_a_late_exclusion_counts_under_another_spelling",
    "test_places.Places.test_a_picked_file_stays_under_every_spelling",
    "test_screens.Screens.test_every_screen_is_the_reviewed_one",
    "test_screens.Screens.test_only_the_line_about_this_mac_is_replaced",
    "test_screens.Screens.test_the_last_line_is_whole_at_every_width",
    "test_sweep.Sweep.test_administrator_prompt_only_after_consent",
    "test_sweep.Sweep.test_cancel_during_removal_stops_and_records",
    "test_sweep.Sweep.test_every_refusal_changes_nothing",
    "test_sweep.Sweep.test_exact_path_needs_its_current_phrase",
    "test_sweep.Sweep.test_excluding_a_system_job_keeps_the_rest_of_the_plan",
    "test_sweep.Sweep.test_excluding_the_only_system_job_ends_the_run",
    "test_sweep.Sweep.test_exclusions_persist_and_apply_everywhere",
    "test_sweep.Sweep.test_incomplete_checks_are_never_called_clean",
    "test_sweep.Sweep.test_launcher_runs_clean_and_narrow_terminals_stay_readable",
    "test_sweep.Sweep.test_links_and_clones_never_reach_other_data",
    "test_sweep.Sweep.test_locked_and_half_removed_folders_are_reported",
    "test_sweep.Sweep.test_only_a_confirmed_system_removal_is_counted",
    "test_sweep.Sweep.test_personal_app_data_is_never_a_target",
    "test_sweep.Sweep.test_plain_output_and_json_never_change_or_escape",
    "test_sweep.Sweep.test_protection_added_while_the_question_is_open",
    "test_sweep.Sweep.test_review_consent_and_honest_summary",
    "test_sweep.Sweep.test_rules_broken_by_a_removal_stop_the_rest",
    "test_sweep.Sweep.test_rules_changed_while_waiting_reach_system_files",
    "test_sweep.Sweep.test_rules_that_break_late_stop_the_rest",
}
# Starts another program to show that the simulated one does not see it.
NEIGHBOR = {"test_other.Other.test_a_script_of_another_project_can_have_the_name_of_an_app"}
# The cases with the most parts begin first. One part means only that a case is
# long and begins before the short ones.
PARTS = {
    "test_bulk.BulkUsage.test_observation_limit_preserves_complete_names_and_sizes": 1,
    "test_busy.BusyItem.test_every_reviewed_kind_keeps_a_file_that_opens_after_every_check": 1,
    "test_choice.Consent.test_a_pasted_return_does_not_choose": 1,
    "test_choice.Consent.test_a_return_held_from_the_launcher_never_chooses": 3,
    "test_faults.CleanFaults.test_a_record_that_cannot_be_saved_stops_what_follows": 4,
    "test_faults.CleanFaults.test_an_end_at_every_step_loses_no_record_and_never_resumes": 8,
    "test_faults.ItemFaults.test_an_agent_learns_what_is_gone_when_a_record_is_not_saved": 2,
    "test_faults.ItemFaults.test_an_end_at_every_step_of_one_item_leaves_its_exact_place": 6,
    "test_faults.ItemFaults.test_an_item_record_that_cannot_be_saved_stops_the_item": 2,
    "test_fuzz.Fuzz.test_answers_from_the_corpus": 4,
    "test_fuzz.Fuzz.test_only_a_return_by_itself_answers_the_question": 4,
    "test_fuzz.Fuzz.test_random_keys_on_every_screen_change_nothing": 4,
    "test_optimize.Optimize.test_a_lock_or_a_record_that_fails_stops_the_rest": 4,
    "test_other.Other.test_the_preview_says_what_it_takes_from_a_support_folder": 1,
    "test_overlap.Overlap.test_two_confirmed_runs_remove_one_file_once": 4,
    "test_overlap.Overlap.test_what_changes_before_the_removal_stays_whole": 3,
    "test_overlap.Overlap.test_what_changes_during_the_removal_is_never_taken": 3,
    "test_places.Places.test_a_picked_file_stays_under_every_spelling": 1,
    "test_provider.Provider.test_guided_local_and_provider_actions_have_distinct_consent": 1,
    "test_release.Release.test_a_release_appears_whole_and_a_repeated_run_completes_it": 1,
    "test_release.Release.test_a_wrong_tag_file_or_release_is_never_published": 1,
    "test_screens.Screens.test_every_screen_is_the_reviewed_one": 6,
    "test_screens.Screens.test_the_last_line_is_whole_at_every_width": 3,
    "test_sweep.Sweep.test_a_file_opened_after_removal_began_is_kept": 1,
    "test_sweep.Sweep.test_every_refusal_changes_nothing": 3,
    "test_uninstall.Uninstall.test_a_failed_lock_or_record_ends_with_an_error": 1,
    "test_uninstall.Uninstall.test_default_catalog_and_explicit_scope": 1,
    "test_verification.Verification.test_cases_in_several_processes_each_count_once": 1,
    "test_verification.Verification.test_the_mutation_gate_accepts_nothing_but_a_caught_change": 1,
}


# The program that the cases of this process start in place of the release binary.
# Only run() can name one. Nothing in the environment does.
program = None


class Share:
    """Which inputs of the running case belong to this part."""
    part, parts, seen, taken = 0, 1, 0, 0


def simulated(names):
    """Those of the cases that run with simulated answers about other programs."""
    return frozenset(names) & SIMULATED


def mine(inputs):
    """The inputs that this part of a case runs, in their order."""
    for one in inputs:
        number, Share.seen = Share.seen, Share.seen + 1
        if number % Share.parts == Share.part:
            Share.taken += 1
            yield one


class Evidence(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []
        Leaving.result = self

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


class Watch:
    """The simulated program does not see a file that a case holds open or a
    program that it started. A case that has one while Drift starts or gets a key
    would pass without the check that it is about, so it fails here.

    Drift runs only on a Mac, and only there is anything asked. What the harness
    itself keeps open is in ours."""
    on, found, ours = False, set(), set()

    @classmethod
    def look(cls, event, given):
        starts = event == "os.forkpty" or event == "subprocess.Popen" and is_drift(given[1])
        if not cls.on or not starts and event not in ("open", "drift.session"):
            return
        running, drift = children(), os.path.realpath(program)
        if event == "open" and drift not in running:
            return
        cls.found |= {f"ran {path}" for path in running - {drift}}
        cls.found |= {f"held {path} open" for path in held() if path not in cls.ours}


def is_drift(words):
    return any(os.fsdecode(word).endswith("/drift") for word in words if not isinstance(word, int))


def children():
    """The programs that this process started and that still run. A child that
    has not started its program yet is only a copy of this process."""
    system, pids, facts, path = ctypes.CDLL(None), (ctypes.c_int * 4096)(), (ctypes.c_uint32 * 34)(), ctypes.create_string_buffer(4096)
    found = set()
    for pid in pids[:max(system.proc_listchildpids(os.getpid(), pids, ctypes.sizeof(pids)), 0)]:
        # PROC_PIDTBSDINFO begins with the flags, and PROC_FLAG_EXEC is one of them.
        if (system.proc_pidinfo(pid, 3, ctypes.c_uint64(0), facts, ctypes.sizeof(facts)) == ctypes.sizeof(facts) and facts[0] & 0x4000
                and system.proc_pidpath(pid, path, len(path)) > 0):
            found.add(os.fsdecode(path.value))
    return found


def held():
    """The files and folders of a case that this process has open, however it
    opened them, or works in. One without a name is no file of a home."""
    here, tests = os.path.realpath(tempfile.gettempdir()) + "/", os.path.realpath(Path(__file__).parents[1]) + "/"
    paths = {os.getcwd()}
    for number in map(int, os.listdir("/dev/fd")):
        with contextlib.suppress(OSError):
            facts = os.fstat(number)
            if facts.st_nlink and (stat.S_ISREG(facts.st_mode) or stat.S_ISDIR(facts.st_mode)):
                paths.add(os.fsdecode(fcntl.fcntl(number, fcntl.F_GETPATH, bytes(1024)).split(b"\0")[0]))
    return {path for path in paths if path.startswith(here) and not f"{path}/".startswith(tests)}


class Leaving:
    """How a process ends early: the run was interrupted, or is gone. A case
    that goes on alone would disturb the next run. The case that is interrupted
    still cleans up, and so does the process. After LEAVE seconds it ends anyway."""
    begun, result = False, None

    @classmethod
    def watch(cls, gate):
        def look(number, _):
            if number == signal.SIGALRM and cls.begun:
                os._exit(1)
            if cls.begun or number == signal.SIGALRM and os.getppid() == gate:
                return
            cls.begun = True
            signal.setitimer(signal.ITIMER_REAL, LEAVE)
            if cls.result:
                # unittest takes the exit for a failure of this input, and
                # would go on with the next one.
                cls.result.failfast = True
            sys.exit("the run was interrupted")
        for number in (signal.SIGALRM, signal.SIGTERM, signal.SIGINT):
            # A run in the background may ignore Control-C. Then so does this.
            if signal.getsignal(number) != signal.SIG_IGN:
                signal.signal(number, look)
        signal.setitimer(signal.ITIMER_REAL, 1, 1)

    @classmethod
    def done(cls):
        """No case runs any more. Nothing may interrupt what cleans up now."""
        cls.begun = True
        signal.setitimer(signal.ITIMER_REAL, 0)


def work(asked, answers):
    """One process. It reads a case and answers with what happened, until
    there is no more. What the case prints comes back with its answer."""
    started = 0

    def count(event, given):
        nonlocal started
        if event == "os.forkpty" or event == "subprocess.Popen" and is_drift(given[1]):
            started += 1
        Watch.look(event, given)
    if sys.platform == "darwin":
        # Before the first case, such as the lock of the run.
        Watch.ours |= held()
    sys.addaudithook(count)
    for line in asked:
        name, Share.part, Share.parts = json.loads(line)
        if not Share.parts:
            # Only what the cases of this module need. The files stay until
            # this process ends.
            importlib.import_module(name).prepare()
            print("{}", file=answers, flush=True)
            continue
        Share.seen = Share.taken = started = 0
        Watch.on, Watch.found = sys.platform == "darwin" and program is not None and name not in NEIGHBOR, set()
        said, begun = io.StringIO(), time.monotonic()
        with tempfile.TemporaryFile() as printed:
            kept = os.dup(1), os.dup(2)
            os.dup2(printed.fileno(), 1)
            os.dup2(printed.fileno(), 2)
            try:
                result = unittest.TextTestRunner(stream=said, verbosity=0, resultclass=Evidence).run(unittest.defaultTestLoader.loadTestsFromName(name))
            finally:
                Watch.on = False
                sys.stdout.flush()
                sys.stderr.flush()
                for number, old in enumerate(kept, 1):
                    os.dup2(old, number)
                    os.close(old)
            printed.seek(0)
            text = printed.read().decode(errors="replace")
        if Leaving.begun:
            return
        for what in sorted(Watch.found):
            said.write(f"{name} {what} beside a program that cannot see it. Take the case out of SIMULATED\n")
        print(json.dumps(dict(name=name, good=result.wasSuccessful() and not Watch.found, ran=result.testsRun, passed=result.passed, skipped=len(result.skipped), expected=len(result.expectedFailures),
                       seen=Share.seen, taken=Share.taken, seconds=time.monotonic() - begun, started=started, printed=text, said=said.getvalue())), file=answers, flush=True)


def keep(command, gate, seconds):
    """Run a command that knows nothing of the run, and answer with its status.
    It has a folder for its files. When it ends, takes too long, or the run is
    interrupted or gone, all that it started is killed and the folder goes."""
    told = []
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        # Only noted, so that nothing is missed while the command starts.
        signal.signal(number, lambda *_: told.append("the run was interrupted"))
    with tempfile.TemporaryDirectory(prefix="drift-beside-") as folder:
        child = subprocess.Popen(command, env=dict(os.environ, TMPDIR=folder), stdin=subprocess.DEVNULL, start_new_session=True)
        end = time.monotonic() + seconds
        while child.poll() is None and not told and os.getppid() == gate:
            if time.monotonic() > end:
                told.append(f"still running after {seconds} s")
            time.sleep(.05)
        end = time.monotonic() + LEAVE
        while time.monotonic() < end:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                break
            except PermissionError:
                pass  # Only processes that have ended and are not collected yet.
            child.poll()
            time.sleep(.01)
    if told:
        sys.exit(f"{command}: {told[0]}")
    return child.wait()


class Beside:
    """A command that runs beside the cases. Its output goes to check, which
    raises when it is wrong."""

    def __init__(self, command, check, seconds, held=()):
        self.command, self.check = command, check
        self.process = subprocess.Popen([sys.executable, "-B", __file__, "beside", str(os.getpid()), str(seconds), json.dumps(held), *map(str, command)],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, pass_fds=held, start_new_session=True)

    def finish(self):
        text = self.process.communicate()[0]
        if self.process.returncode:
            raise RuntimeError(f"{self.command} ended with {self.process.returncode}\n{text}")
        self.check(text)

    def leave(self):
        self.process.terminate()

    def stop(self):
        ended(self.process)


def ended(process):
    try:
        process.wait(LEAVE + 5)
    except subprocess.TimeoutExpired:
        print("A process of the run did not end by itself. It may have left files behind", file=sys.stderr)
        process.kill()
        process.wait()


class Worker:
    """One of the processes. It is asked over a pipe, because everything that a
    case starts inherits its standard input.

    A socket would not do. What a case starts has a copy of it for a moment. If
    that is closed while Drift or lsof looks at it, macOS ends every wait for the
    socket with "Bad file descriptor", here too."""

    def __init__(self, held=(), program=None):
        self.busy, self.before = False, "no case"
        (asked, ask), (answers, answer) = os.pipe(), os.pipe()
        self.ask, self.answers = open(ask, "w"), open(answers)
        with open(asked), open(answer, "w"):
            self.process = subprocess.Popen([sys.executable, "-B", __file__, "work", json.dumps([asked, answer]), str(os.getpid()), json.dumps(held), *([str(program)] if program else [])],
                                            stdin=subprocess.DEVNULL, pass_fds=(asked, answer, *held))

    def run(self, name, part, parts):
        self.busy = True
        try:
            self.ask.write(json.dumps([name, part, parts]) + "\n")
            self.ask.flush()
            answer = self.answers.readline()
        except BrokenPipeError:
            answer = ""
        if not answer:
            raise RuntimeError(f"the process that ran {name} ended with {self.process.wait()}. Before that it ran {self.before}")
        self.busy, self.before = False, name
        return json.loads(answer)

    def leave(self):
        """Without another case the process ends by itself and removes what it
        made for all its cases. In the middle of a case it has to be told."""
        with contextlib.suppress(OSError):
            self.ask.close()
        if self.busy:
            self.process.terminate()

    def stop(self):
        ended(self.process)
        self.answers.close()


class Outcome:
    """What all processes saw, with the fields of one result of unittest."""

    def __init__(self):
        self.passed, self.skipped, self.expectedFailures, self.failed, self.testsRun = [], [], [], [], 0

    def wasSuccessful(self):
        return not self.failed

    def add(self, name, answers):
        """All parts of one case. It counts as one, and only when each part
        passed and together they ran every input once."""
        why = [answer["said"] for answer in answers if not answer["good"] or answer["passed"] != [name] or answer["ran"] != 1]
        if len(answers) > 1 and (len({answer["seen"] for answer in answers}) != 1 or not answers[0]["seen"] or sum(answer["taken"] for answer in answers) != answers[0]["seen"]):
            why.append(f"the parts did not run each input once: {[(answer['taken'], answer['seen']) for answer in answers]}\n")
        self.testsRun += 1
        self.skipped += [name] * any(answer["skipped"] for answer in answers)
        self.expectedFailures += [name] * any(answer["expected"] for answer in answers)
        (self.failed if why else self.passed).append(name)
        parts = f" in {len(answers)} parts" if len(answers) > 1 else ""
        print("".join(answer["printed"] for answer in answers) + f"{name} ... {'FAILED' if why else 'ok'} "
              f"({sum(answer['seconds'] for answer in answers):.1f} s{parts}, {sum(answer['started'] for answer in answers)} starts of Drift)", flush=True)
        for text in why:
            print(text, flush=True)


def run(names, workers=WORKERS, alone=ALONE, parts=PARTS, beside=(), held=(), prepared=PREPARED, program=None):
    """Every case once. The long ones begin first, so none is left at the end.
    beside has commands with their checks and limits in seconds. held are the
    open files whose locks last until every process has ended. program takes the
    place of the release binary."""
    outcome, lock, broken = Outcome(), threading.Lock(), []
    waiting = [(name, part, parts.get(name, 1)) for name in sorted(names - alone, key=lambda name: (-parts.get(name, 0), name)) for part in range(parts.get(name, 1))]
    found = {name: [] for name in names}

    def finish(name, answer, of):
        with lock:
            found[name].append(answer)
            if len(found[name]) == of:
                outcome.add(name, found[name])

    def take():
        try:
            worker = Worker(held, program)
            pool.append(worker)
            while not broken:
                with lock:
                    if not waiting:
                        return
                    name, part, of = waiting.pop(0)
                finish(name, worker.run(name, part, of), of)
        except BaseException as error:
            broken.append(error)

    def make():
        # One process for all cases that run alone.
        try:
            worker = Worker(held, program)
            pool.append(worker)
            last.append(worker)
            for module in sorted({name.split(".")[0] for name in names & alone} & prepared):
                worker.run(module, 0, 0)
        except BaseException as error:
            broken.append(error)

    def follow(other):
        try:
            other.finish()
        except BaseException as error:
            broken.append(error)
    pool, last = [], []
    try:
        threads = [threading.Thread(target=take, daemon=True) for _ in range(min(workers, len(waiting)))]
        for given in beside:
            pool.append(Beside(*given, held=held))
            threads.append(threading.Thread(target=follow, args=(pool[-1],), daemon=True))
        if names & alone:
            threads.append(threading.Thread(target=make, daemon=True))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if broken:
            raise broken[0]
        for name in sorted(names & alone):
            finish(name, last[0].run(name, 0, 1), 1)
    except BaseException as error:
        # No thread takes another case.
        broken.append(error)
        raise
    finally:
        for worker in pool:
            worker.leave()
        for worker in pool:
            worker.stop()
    return outcome


if __name__ == "__main__":
    # The cases import this module by its name. Both have to be the same one.
    sys.modules["pool"] = sys.modules["__main__"]
    if sys.argv[1:2] == ["beside"]:
        for kept in json.loads(sys.argv[4]):
            os.set_inheritable(kept, False)
        sys.exit(keep(sys.argv[5:], int(sys.argv[2]), float(sys.argv[3])))
    elif sys.argv[1:2] == ["work"]:
        for kept in json.loads(sys.argv[4]):
            os.set_inheritable(kept, False)
        program = sys.argv[5] if sys.argv[5:] else None
        asked, answers = json.loads(sys.argv[2])
        for end in asked, answers:
            os.set_inheritable(end, False)
        Leaving.watch(int(sys.argv[3]))
        try:
            work(open(asked), open(answers, "w"))
        except BrokenPipeError:
            pass  # Nobody waits for this answer any more.
        finally:
            Leaving.done()
    else:
        sys.exit(__doc__)
