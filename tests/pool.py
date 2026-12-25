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
import importlib
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

WORKERS = 12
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
# After a merge, the cases of these modules get the program of
# tests/native/simulated.blood, in which no other program of the Mac runs. They are
# about what Drift does with a home, a terminal or its records. All others ask macOS.
SIMULATED = {"test_choice", "test_faults", "test_fuzz", "test_optimize", "test_other", "test_overlap", "test_places", "test_screens", "test_sweep"}
# Except these. Real keys at real times, held and pasted ones, have to tell whether
# somebody meant to answer, and files are opened while Drift already runs.
LIVE = {
    "test_other.Other.test_an_app_that_could_be_running_is_left_alone",
    "test_choice.Consent.test_a_pasted_return_does_not_choose",
    "test_choice.Consent.test_a_program_that_was_held_up_does_not_take_a_paste_for_a_key",
    "test_choice.Consent.test_a_return_from_the_details_or_the_exclusions_does_not_choose",
    "test_choice.Consent.test_a_return_held_from_the_launcher_never_chooses",
    "test_choice.Consent.test_a_shell_in_between_starts_the_wait_again",
    "test_choice.Consent.test_keys_from_before_the_question_do_not_answer_it",
    "test_overlap.Overlap.test_what_changes_before_the_removal_stays_whole",
    "test_sweep.Sweep.test_system_files_are_bound_to_their_reviewed_identity",
}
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


class Share:
    """Which inputs of the running case belong to this part."""
    part, parts, seen, taken = 0, 1, 0, 0


def simulated(names):
    """Those of the cases that run with simulated answers about other programs."""
    return frozenset(name for name in names if name.split(".")[0] in SIMULATED) - LIVE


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


def work(end):
    """One process. It reads a case and answers with what happened, until
    there is no more. What the case prints comes back with its answer."""
    started = 0

    def count(event, given):
        nonlocal started
        if event == "os.forkpty" or event == "subprocess.Popen" and any(os.fsdecode(word).endswith("/drift") for word in given[1] if not isinstance(word, int)):
            started += 1
    sys.addaudithook(count)
    for line in end.makefile():
        name, Share.part, Share.parts = json.loads(line)
        if not Share.parts:
            # Only what the cases of this module need. The files stay until
            # this process ends.
            importlib.import_module(name).prepare()
            end.sendall(b"{}\n")
            continue
        Share.seen = Share.taken = started = 0
        said, begun = io.StringIO(), time.monotonic()
        with tempfile.TemporaryFile() as printed:
            kept = os.dup(1), os.dup(2)
            os.dup2(printed.fileno(), 1)
            os.dup2(printed.fileno(), 2)
            try:
                result = unittest.TextTestRunner(stream=said, verbosity=0, resultclass=Evidence).run(unittest.defaultTestLoader.loadTestsFromName(name))
            finally:
                sys.stdout.flush()
                sys.stderr.flush()
                for number, old in enumerate(kept, 1):
                    os.dup2(old, number)
                    os.close(old)
            printed.seek(0)
            text = printed.read().decode(errors="replace")
        if Leaving.begun:
            return
        end.sendall(json.dumps(dict(name=name, good=result.wasSuccessful(), ran=result.testsRun, passed=result.passed, skipped=len(result.skipped), expected=len(result.expectedFailures),
                       seen=Share.seen, taken=Share.taken, seconds=time.monotonic() - begun, started=started, printed=text, said=said.getvalue())).encode() + b"\n")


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
    """One of the processes. It is asked over a socket, because everything
    that a case starts inherits its standard input."""

    def __init__(self, held=(), program=None):
        self.busy, self.before = False, "no case"
        self.end, there = socket.socketpair()
        with there:
            self.process = subprocess.Popen([sys.executable, "-B", __file__, "work", str(there.fileno()), str(os.getpid()), json.dumps(held)], stdin=subprocess.DEVNULL, pass_fds=(there.fileno(), *held),
                                            env=dict(os.environ, **({"TEST_PROGRAM": str(program)} if program else {})))
            self.line = self.end.makefile("rw")

    def run(self, name, part, parts):
        self.busy = True
        try:
            self.line.write(json.dumps([name, part, parts]) + "\n")
            self.line.flush()
            answer = self.line.readline()
        except (BrokenPipeError, ConnectionResetError):
            answer = ""
        if not answer:
            raise RuntimeError(f"the process that ran {name} ended with {self.process.wait()}. Before that it ran {self.before}")
        self.busy, self.before = False, name
        return json.loads(answer)

    def leave(self):
        """Without another case the process ends by itself and removes what it
        made for all its cases. In the middle of a case it has to be told."""
        with contextlib.suppress(OSError):
            self.end.shutdown(socket.SHUT_RDWR)
        if self.busy:
            self.process.terminate()

    def stop(self):
        ended(self.process)
        with contextlib.suppress(OSError):
            self.line.close()
        self.end.close()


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
        with socket.socket(fileno=int(sys.argv[2])) as end:
            end.set_inheritable(False)
            Leaving.watch(int(sys.argv[3]))
            try:
                work(end)
            except (BrokenPipeError, ConnectionResetError):
                pass  # Nobody waits for this answer any more.
            finally:
                Leaving.done()
    else:
        sys.exit(__doc__)
