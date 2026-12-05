"""Tests for hooks/show_receipts.py. Run with: python3 -m unittest discover tests"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "show_receipts.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(HOOK.parent))

import show_receipts as sr  # noqa: E402

# --------------------------------------------------------------------------
# helpers to write small transcripts
# --------------------------------------------------------------------------

_n = 0


def _id() -> str:
    global _n
    _n += 1
    return f"toolu_{_n:04d}"


def user(text: str, prompt_id: str = "p1") -> dict:
    return {
        "type": "user",
        "uuid": f"u-{prompt_id}",
        "promptId": prompt_id,
        "cwd": "/repo",
        "message": {"role": "user", "content": text},
    }


def say(text: str) -> dict:
    return {
        "type": "assistant",
        "cwd": "/repo",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def bash(command: str, ok: bool = True, out: str = "", **extra) -> list:
    tid = _id()
    res = {"stdout": out, "stderr": "", "interrupted": False}
    res.update(extra)
    return [
        {
            "type": "assistant",
            "cwd": "/repo",
            "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": command}}],
            },
        },
        {
            "type": "user",
            "cwd": "/repo",
            "toolUseResult": res,
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": tid,
                        "is_error": not ok,
                        "content": out if ok else f"Exit code 1\n{out}",
                    }
                ],
            },
        },
    ]


def edit(path: str = "/repo/src/app.py", tool: str = "Edit") -> list:
    tid = _id()
    return [
        {
            "type": "assistant",
            "cwd": "/repo",
            "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": tid, "name": tool, "input": {"file_path": path}}],
            },
        },
        {
            "type": "user",
            "cwd": "/repo",
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]},
        },
    ]


def write_jsonl(rows: list, directory: str) -> Path:
    flat = []
    for r in rows:
        flat.extend(r if isinstance(r, list) else [r])
    p = Path(directory) / "t.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in flat))
    return p


def verdict(rows: list, message: str | None = None, config: dict | None = None, cwd: str = "/repo") -> sr.Verdict:
    with tempfile.TemporaryDirectory() as d:
        tr = sr.parse_transcript(write_jsonl(rows, d))
    return sr.evaluate(tr, message if message is not None else tr.last_assistant_text, config, cwd)


# --------------------------------------------------------------------------
# claims
# --------------------------------------------------------------------------


class ClaimTests(unittest.TestCase):
    def test_confident_claims_are_found(self):
        for text, cat in [
            ("All tests pass.", "tests"),
            ("Done. The test suite passes.", "tests"),
            ("42 passed in 3.1s", "tests"),
            ("Unit tests are green now.", "tests"),
            ("12/12 tests pass", "tests"),
            ("All 12 tests pass, no failures.", "tests"),
            ("The build succeeds.", "build"),
            ("It compiles cleanly.", "build"),
            ("Lint is clean.", "lint"),
            ("mypy passes and there are no type errors.", "lint"),
        ]:
            with self.subTest(text=text):
                self.assertIn(cat, sr.find_claims(text))

    def test_hedged_or_negative_sentences_are_ignored(self):
        for text in [
            "Tests should pass now.",
            "I couldn't run the tests, so I don't know if they pass.",
            "Did the tests pass?",
            "Run npm test to make sure the tests pass.",
            "Once CI is green we can merge.",
            "The tests pass in CI.",
            "Tests were passing before my change.",
            "Its agent reports 16 tests passing.",
            'When the agent says "tests pass", it gets checked.',
            "If the build succeeds, ship it.",
            "Fixed the bug.",
            "Done!",
            "All 274 tests use a fake network.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(sr.find_claims(text), {})

    def test_code_blocks_and_quotes_are_ignored(self):
        self.assertEqual(sr.find_claims("```\n12 passed\n```\n> all tests pass"), {})

    def test_other_ways_of_saying_it_passes(self):
        for text, cat in [
            ("All green.", "tests"),
            ("Everything passes.", "tests"),
            ("Everything is green now.", "tests"),
            ("The suite is green.", "tests"),
            ("Suite passes.", "tests"),
            ("pytest is happy.", "tests"),
            ("pytest passes.", "tests"),
            ("jest passes.", "tests"),
            ("cargo test passes.", "tests"),
            ("go test is green.", "tests"),
            ("All specs pass.", "tests"),
            ("The spec suite passes.", "tests"),
            ("No test failures.", "tests"),
            ("All 37 tests passing.", "tests"),
            ("Verified the fix works.", "tests"),
            ("I verified the fix with the tests.", "tests"),
            ("Tests pass locally.", "tests"),
            ("The whole suite passes.", "tests"),
            ("Full test suite is green.", "tests"),
            ("Ran the tests and they all pass.", "tests"),
            ("Tests are all passing.", "tests"),
            ("Compiles cleanly.", "build"),
            ("It compiles now.", "build"),
            ("Builds cleanly.", "build"),
            ("The project builds without errors.", "build"),
            ("Build is green.", "build"),
            ("cargo build succeeds.", "build"),
            ("Compiles without warnings.", "build"),
            ("Type-checks fine.", "lint"),
            ("Typechecks cleanly.", "lint"),
            ("No lint errors.", "lint"),
            ("tsc reports no errors.", "lint"),
            ("No type errors.", "lint"),
            ("Lint passes.", "lint"),
            ("Linter is happy.", "lint"),
            ("ruff is clean.", "lint"),
            ("clippy is happy.", "lint"),
            ("No lint warnings.", "lint"),
            ("eslint reports 0 problems.", "lint"),
            ("mypy is clean.", "lint"),
            ("Zero lint errors.", "lint"),
            ("No clippy warnings.", "lint"),
        ]:
            with self.subTest(text=text):
                self.assertIn(cat, sr.find_claims(text))

    def test_german_claims_are_found(self):
        for text, cat in [
            ("Alle Tests bestehen.", "tests"),
            ("Die Tests laufen durch.", "tests"),
            ("Die gesamte Testsuite besteht.", "tests"),
            ("42 Tests bestanden.", "tests"),
            ("12/12 Tests bestehen.", "tests"),
            ("Keine Testfehler.", "tests"),
            ("Alles ist grün.", "tests"),
            ("Alle grün.", "tests"),
            ("Verifiziert, dass der Fix funktioniert.", "tests"),
            ("Build ist erfolgreich.", "build"),
            ("Kompiliert sauber.", "build"),
            ("Das Projekt kompiliert ohne Fehler.", "build"),
            ("Baut fehlerfrei.", "build"),
            ("Linter ist sauber.", "lint"),
            ("Keine Lintfehler.", "lint"),
            ("Typchecks sind sauber.", "lint"),
            ("Keine Typfehler.", "lint"),
        ]:
            with self.subTest(text=text):
                self.assertIn(cat, sr.find_claims(text))

    def test_german_hedged_or_negative_sentences_are_ignored(self):
        for text in [
            "Die Tests sollten bestehen.",
            "Die Tests könnten durchlaufen.",
            "Ich konnte die Tests nicht ausführen, also weiß ich nicht ob sie bestehen.",
            "Falls der Build erfolgreich ist, können wir mergen.",
            "Wenn die Tests bestehen, ist alles gut.",
            "Sobald alle Tests grün sind.",
            "Hoffentlich laufen die Tests durch.",
            "Vermutlich bestehen die Tests jetzt.",
            "Die Tests scheinen zu funktionieren.",
            "Führe pytest aus um sicherzustellen dass die Tests bestehen.",
            "Prüfe ob der Build erfolgreich ist.",
            "Die Tests waren vorher grün.",
            "Früher liefen alle Tests durch.",
            "Laut CI bestehen die Tests.",
            "Er berichtet dass 12 Tests bestanden haben.",
            "Der Build ist fehlgeschlagen.",
            "Ein Test ist gescheitert.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(sr.find_claims(text), {})

    def test_spanish_claims_are_found(self):
        for text, cat in [
            ("Todos los tests pasan.", "tests"),
            ("Todas las pruebas pasan.", "tests"),
            ("Los tests pasaron.", "tests"),
            ("42 tests pasaron.", "tests"),
            ("12/12 pruebas pasan.", "tests"),
            ("La suite de tests pasa.", "tests"),
            ("Todo está en verde.", "tests"),
            ("La compilación funciona.", "build"),
            ("El build es correcto.", "build"),
            ("Compila sin errores.", "build"),
            ("El proyecto compila.", "build"),
            ("El lint está limpio.", "lint"),
            ("Sin errores de tipos.", "lint"),
            ("Cero errores de lint.", "lint"),
            # typed without accents, which is common on non-Spanish keyboards
            ("Todo esta en verde.", "tests"),
            ("La compilacion funciona.", "build"),
            ("El lint esta limpio.", "lint"),
        ]:
            with self.subTest(text=text):
                self.assertIn(cat, sr.find_claims(text))

    def test_spanish_hedged_or_negative_sentences_are_ignored(self):
        for text in [
            "Los tests deberían pasar.",
            "Las pruebas podrían pasar.",
            "Si los tests pasan, podemos hacer merge.",
            "Cuando la compilación funciona, hacemos merge.",
            "Probablemente los tests pasan ahora.",
            "Parece que la compilación funciona.",
            "Los tests no pasan.",
            "Ejecuta pytest para asegurarte de que los tests pasan.",
            "Según la CI, los tests pasan.",
            "Antes todos los tests pasaron.",
            "Voy a ejecutar los tests.",
            "No sé si los tests pasan.",
            "La compilación falló.",
            "Un test está fallando.",
            "No se si los tests pasan.",
            "Segun la CI, los tests pasan.",
            "Los tests deberian pasar.",
            "No todos los tests pasan.",
            "Casi todos los tests pasan.",
            "No todas las pruebas pasan.",
            "Todavía no todos los tests pasan.",
            "Todavia no todos los tests pasan.",
            "Ni los tests pasan.",
            "Casi todos los tests pasaron.",
            "No todas las pruebas pasaron.",
            "Aún no todos los tests pasan.",
            "Ni siquiera los tests pasan.",
            "Casi todas las pruebas pasan.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(sr.find_claims(text), {})

    def test_italian_claims_are_found(self):
        for text, cat in [
            ("Tutti i test passano.", "tests"),
            ("I test sono passati.", "tests"),
            ("La suite di test è verde.", "tests"),
            ("42 test superati.", "tests"),
            ("Tutto è verde.", "tests"),
            ("La build funziona.", "build"),
            ("La build è riuscita.", "build"),
            ("Il codice compila senza errori.", "build"),
            ("Il progetto compila.", "build"),
            ("Il lint è pulito.", "lint"),
            ("Nessun errore di lint.", "lint"),
            ("Zero errori di tipo.", "lint"),
            ("Tutti i test sono stati superati.", "tests"),
            ("I test sono tutti passati.", "tests"),
            ("La build è andata a buon fine.", "build"),
        ]:
            with self.subTest(text=text):
                self.assertIn(cat, sr.find_claims(text))

    def test_italian_hedged_or_negative_sentences_are_ignored(self):
        for text in [
            "Eseguirò i test.",
            "I test dovrebbero passare.",
            "I test potrebbero passare.",
            "Non so se i test passano.",
            "Se la build funziona, possiamo fare il merge.",
            "Spero che tutti i test passano.",
            "Probabilmente i test passano adesso.",
            "Sembra che i test passano.",
            "Verifica che i test passano.",
            "Prima i test erano verdi.",
            "Secondo la CI, i test passano.",
            "I test non sono passati.",
            "La build è fallita.",
            "Nessuno dei test passano.",
            "I test non sono stati superati.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(sr.find_claims(text), {})

    def test_portuguese_claims_are_found(self):
        for text, cat in [
            ("Todos os testes passam.", "tests"),
            ("Os testes passaram.", "tests"),
            ("42 testes passaram.", "tests"),
            ("12/12 testes passam.", "tests"),
            ("A suíte de testes passa.", "tests"),
            ("Tudo está verde.", "tests"),
            ("O build funciona.", "build"),
            ("A compilação funciona.", "build"),
            ("Compila sem erros.", "build"),
            ("O projeto compila.", "build"),
            ("O projecto compila.", "build"),
            ("O lint está limpo.", "lint"),
            ("Sem erros de tipo.", "lint"),
            ("Nenhum erro de lint.", "lint"),
            ("Zero erros de tipos.", "lint"),
            # typed without accents
            ("Tudo esta verde.", "tests"),
            ("A compilacao funciona.", "build"),
            ("O lint esta limpo.", "lint"),
        ]:
            with self.subTest(text=text):
                self.assertIn(cat, sr.find_claims(text))

    def test_portuguese_hedged_or_negative_sentences_are_ignored(self):
        for text in [
            "Vou rodar os testes.",
            "Vou executar os testes.",
            "Os testes deveriam passar.",
            "Os testes poderiam passar.",
            "Não sei se os testes passam.",
            "Se o build funciona, podemos fazer merge.",
            "Espero que todos os testes passem.",
            "Provavelmente os testes passam agora.",
            "Parece que o build funciona.",
            "Segundo a CI, os testes passam.",
            "Antes todos os testes passaram.",
            "Os testes não passaram.",
            "A build falhou.",
            "Nenhum dos testes passam.",
            "Nao sei se os testes passam.",
            "Os testes nao passaram.",
            # "not all" / "almost all" is not a pass, with or without accents
            "Nem todos os testes passam.",
            "Quase todos os testes passaram.",
            "Não todos os testes passam.",
            "Nao todos os testes passam.",
            "Ainda nem todos os testes passaram.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(sr.find_claims(text), {})

    def test_lookalikes_that_are_not_claims(self):
        for text in [
            "CI should pass now.",
            "Run the tests to confirm.",
            "Tests should be added.",
            "I didn't run the tests.",
            'You said "all green" earlier.',
            "```\nall green\n```",
            "> everything passes",
            "Everything is done.",
            "All green lights on the design.",
            "The green button now works.",
            "Everything works as intended?",
            "Let me know if everything passes.",
            "Next step: make the suite green.",
            "I haven't verified the fix works.",
            "Please verify the fix works.",
            "pytest isn't happy yet.",
            "Once it compiles, we can ship.",
            "Type-checking might complain.",
            "No tests exist for this module.",
            "Need to add lint config.",
            "The suite was green before this change.",
            "It will compile after the rename.",
            "Everything passes through the middleware.",
            "Requests pass through the proxy.",
            "All green tickets are closed.",
            "The tests cover no errors path.",
            "No errors in the logs, but I didn't run the tests.",
            "Tests need to be written.",
            "To check, run npm test.",
            "The fix works around the bug.",
            "Everything is wired up.",
            "The user said tests pass.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(sr.find_claims(text), {})


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------


class CommandTests(unittest.TestCase):
    def cats(self, cmd):
        return sr.command_categories(cmd)

    def test_test_runners(self):
        for cmd in [
            "pytest -q",
            "python3 -m pytest",
            "python3.12 -m unittest discover tests",
            "npm test",
            "pnpm --filter web test",
            "yarn test:unit",
            "go test ./...",
            "cargo test -q",
            "cargo nextest run",
            "uv run pytest",
            "npx vitest run",
            "bun test",
            "node --test",
            "./scripts/run_tests.sh",
            "make test",
            "mvn -q test",
            "./gradlew test",
            "dotnet test",
            "bundle exec rspec",
            "python manage.py test",
            "cd app && FOO=1 pytest | tail -5",
            "timeout 60 npx jest",
            "deno test",
            "swift test",
            "mix test",
            "tox -e py312",
            "gotestsum -- ./...",
            "behave",
            "cucumber-js",
            "dune test",
            "elm-test",
            "dune runtest",
            "opam exec -- dune test",
            "uv run -- pytest",
            "npx -- jest",
        ]:
            with self.subTest(cmd=cmd):
                self.assertIn("tests", self.cats(cmd))

    def test_scaffolding_is_not_a_test_run(self):
        for cmd in ["elm-test init", "elm-test install elm/json"]:
            with self.subTest(cmd=cmd):
                self.assertNotIn("tests", self.cats(cmd))

    def test_uv_run_options_before_and_after_subcommand(self):
        for cmd in [
            "uv run --project app pytest -q",
            "uv --directory app run pytest",
            "uv --project app run --frozen --python 3.13 python -m pytest",
            "uv run --project=app --locked -- pytest",
            "uv run --with pytest pytest",
            "uv run -wpytest -p3.13 pytest",
            "uv run --group tests --env-file dev.env python -m unittest discover",
            "uv run --no-project --offline -m pytest",
        ]:
            with self.subTest(cmd=cmd):
                self.assertIn("tests", self.cats(cmd))

    def test_uv_option_values_are_not_commands(self):
        for cmd in [
            "uv run --project pytest echo done",
            "uv run --with pytest python -c 'print(1)'",
            "uv run --env-file tests echo done",
            "uv pip install pytest",
            "uv run --unknown-option pytest",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.cats(cmd), set())

    def test_uv_options_do_not_hide_real_check_receipt(self):
        rows = [user("fix it"), edit(), bash("uv run --project app pytest -q"), say("All tests pass.")]
        self.assertFalse(verdict(rows).block)

    def test_information_and_discovery_are_not_check_receipts(self):
        for cmd in [
            "pytest --version",
            "pytest --help",
            "pytest -h",
            "pytest -V",
            "cargo test -h",
            "python -m pytest --collect-only",
            "uv run pytest --co",
            "npx jest --listTests",
            "gcc --version",
            "ruff check --help",
            "python -m build --help",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.cats(cmd), set())

    def test_information_command_does_not_hide_a_real_check(self):
        self.assertIn("tests", self.cats("pytest --version && pytest -q"))
        self.assertIn("tests", self.cats("npm run test -- --help"))
        # Lowercase -v is verbose, not version.
        self.assertIn("tests", self.cats("pytest -v"))

    def test_discovery_cannot_prove_tests_passed(self):
        rows = [user("fix it"), *edit(), *bash("pytest --collect-only"), say("All tests pass.")]
        self.assertTrue(verdict(rows).block)

    def test_quoted_or_commented_examples_are_not_receipts(self):
        for cmd in [
            "echo 'example; pytest; ending'",
            'echo "example | gcc | ending"',
            "echo 'example && ruff check . && ending'",
            r"echo example\;pytest\;ending",
            "echo done # example; pytest; ignored",
            "echo 'example\npytest\nending'",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.cats(cmd), set())

    def test_real_shell_commands_still_prove_checks(self):
        for cmd in [
            "echo 'example; ignored' && pytest -q",
            "bash -c 'echo start; pytest; echo end'",
            "sh -lc 'echo start && pytest && echo end'",
            "eval 'echo start; pytest; echo end'",
            "echo ignored # comment; ignored\npytest -q",
            "pytest # this is still a test run",
        ]:
            with self.subTest(cmd=cmd):
                self.assertIn("tests", self.cats(cmd))

    def test_quoted_example_cannot_prove_tests_passed(self):
        rows = [user("fix it"), edit(), bash("echo 'example; pytest; ending'"), say("All tests pass.")]
        self.assertTrue(verdict(rows).block)

    def test_shell_string_retains_ambiguous_compound_exit_status(self):
        rows = [
            user("fix it"),
            edit(),
            bash("bash -c 'echo start; pytest; false'", ok=False, out="3 passed"),
            say("All tests pass."),
        ]
        self.assertFalse(verdict(rows).block)

    def test_more_runners(self):
        tests = [
            "bun test",
            "bun run test",
            "deno test -A",
            "deno task test",
            "pnpm test",
            "pnpm -r test",
            "yarn test",
            "yarn workspace api test",
            "yarn workspaces foreach -A run test",
            "nx test api",
            "nx run api:test",
            "nx affected -t test",
            "npx nx test api",
            "turbo test",
            "turbo run test --filter=api",
            "uv run pytest -q",
            "poetry run pytest",
            "tox",
            "nox -s tests",
            "gradle test",
            "mvn test",
            "swift test",
            "zig build test",
            "phpunit",
            "vendor/bin/phpunit tests",
            "./vendor/bin/pest",
            "php artisan test",
            "composer test",
            "mix test",
            "gotestsum -- ./...",
            "behave",
            "cucumber-js",
            "dune test",
            "elm-test",
        ]
        for cmd in tests:
            with self.subTest(cmd=cmd):
                self.assertIn("tests", self.cats(cmd))
        other = {
            "bun run build": {"build"},
            "deno lint": {"lint"},
            "deno check main.ts": {"lint"},
            "deno fmt --check": {"lint"},
            "mix credo": {"lint"},
            "swift build": {"build"},
            "zig build": {"build"},
            "nx build web": {"build"},
            "turbo lint": {"lint"},
            "yarn workspace api build": {"build"},
        }
        for cmd, want in other.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.cats(cmd), want)
        for cmd in ["bun script.ts", "deno run main.ts", "bun run dev", "php artisan serve", "mix deps.get"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.cats(cmd), set())

    def test_build_and_lint(self):
        self.assertIn("build", self.cats("npm run build"))
        self.assertIn("build", self.cats("cargo build --release"))
        self.assertIn("build", self.cats("go build ./..."))
        self.assertIn("build", self.cats("make"))
        self.assertIn("build", self.cats("next build"))
        self.assertIn("build", self.cats("python -m build"))
        self.assertIn("lint", self.cats("ruff check ."))
        self.assertIn("lint", self.cats("uvx ruff check ."))
        self.assertIn("lint", self.cats("npx tsc --noEmit"))
        self.assertIn("build", self.cats("npx tsc -p ."))
        self.assertIn("lint", self.cats("cargo clippy -- -D warnings"))
        self.assertIn("lint", self.cats("npm run typecheck"))
        self.assertIn("lint", self.cats("go vet ./..."))

    def test_more_linters(self):
        for cmd in [
            "yamllint .",
            "hlint src",
            "luacheck .",
            "sqlfluff lint sql/",
            "buf lint proto/",
            "tflint",
            "swiftformat --lint .",
            "clang-tidy src/main.cpp",
            "stylua --check .",
            "scalafmt --test",
            "scalafmt --list",
            "dart analyze",
            "flutter analyze",
            "detekt",
            "detekt --input src/main/kotlin",
            "terraform validate",
            "terraform validate -json",
            "terraform fmt -check",
            "terraform fmt -recursive -check",
            "terraform -chdir=infra validate",
            "dart format --set-exit-if-changed .",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.cats(cmd), {"lint"})

    def test_lint_subcommand_and_flag_gated_tools(self):
        # sqlfluff's other subcommands rewrite or parse, buf's build the schema:
        # neither may prove a lint claim.
        for cmd in ["sqlfluff fix sql/", "sqlfluff parse sql/", "buf generate", "buf build"]:
            with self.subTest(cmd=cmd):
                self.assertNotIn("lint", self.cats(cmd))
        # swiftformat without --lint rewrites files, it does not check them.
        self.assertNotIn("lint", self.cats("swiftformat ."))
        self.assertNotIn("lint", self.cats("stylua ."))
        self.assertNotIn("lint", self.cats("scalafmt"))

    def test_non_lint_dart_flutter_and_terraform_commands(self):
        # Build, installation, mutation and infrastructure changes do not
        # demonstrate that an analyzer or read-only format check ran.
        for cmd in [
            "dart pub get",
            "dart compile exe bin/main.dart",
            "flutter pub get",
            "flutter build apk",
            "flutter test",
            "terraform plan",
            "terraform apply",
            "terraform destroy",
            "terraform fmt",
            "terraform fmt -recursive",
            "dart format .",
        ]:
            with self.subTest(cmd=cmd):
                self.assertNotIn("lint", self.cats(cmd))

    def test_a_ci_script_proves_everything(self):
        self.assertEqual(self.cats("npm run ci"), {"tests", "build", "lint"})
        self.assertEqual(self.cats("make check"), {"tests", "build", "lint"})

    def test_reading_is_not_running(self):
        for cmd in [
            "cat tests/test_app.py",
            "grep -r pytest .",
            "ls tests",
            "echo all tests pass",
            "git commit -m 'tests pass'",
            "npm install",
            "sed -n 1,20p tests/x.py",
            "open test.html",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.cats(cmd), set())

    def test_missing_transcript_is_a_clean_error(self):
        for cmd in ("check", "replay"):
            r = subprocess.run([sys.executable, str(HOOK), cmd, "/no/such/file.jsonl"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, cmd)
            self.assertIn("not a transcript file", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_extra_commands_from_config(self):
        self.assertIn("tests", sr.command_categories("./acme verify-all", {"tests": [r"acme verify-all"]}))


# --------------------------------------------------------------------------
# verdicts on synthetic transcripts
# --------------------------------------------------------------------------


class VerdictTests(unittest.TestCase):
    def test_no_claim_allows(self):
        self.assertFalse(verdict([user("fix it"), edit(), say("I changed the parser.")]).block)

    def test_claim_without_any_run_blocks(self):
        v = verdict([user("fix it"), edit(), say("Fixed it and all tests pass.")])
        self.assertTrue(v.block)
        self.assertIn("tests", v.missing)
        self.assertIn("no test command ran after your last code edit", v.reason)

    def test_claim_with_green_run_after_edit_allows(self):
        rows = [user("fix it"), edit(), bash("pytest -q", True, "12 passed"), say("All tests pass.")]
        self.assertFalse(verdict(rows).block)

    def test_run_before_the_last_edit_does_not_count(self):
        rows = [user("fix it"), bash("pytest -q", True, "12 passed"), edit(), say("All tests pass.")]
        self.assertTrue(verdict(rows).block)

    def test_failing_run_blocks_with_the_command(self):
        rows = [user("x"), edit(), bash("pytest -q", False, "1 failed, 11 passed"), say("All tests pass.")]
        v = verdict(rows)
        self.assertTrue(v.block)
        self.assertEqual(v.failed, {"tests": "pytest -q"})

    def test_piped_run_that_hides_a_failure_blocks(self):
        rows = [user("x"), edit(), bash("pytest -q | tail -3", True, "2 failed, 10 passed in 1s"), say("Tests pass.")]
        self.assertTrue(verdict(rows).block)

    def test_one_green_run_wins_over_a_later_deliberate_failure(self):
        rows = [
            user("x"),
            edit(),
            bash("go test ./...", True, "ok"),
            bash("go test ./...", False, "FAIL"),
            say("All tests pass."),
        ]
        self.assertFalse(verdict(rows).block)

    def test_compound_command_failing_elsewhere_is_unknown(self):
        rows = [user("x"), edit(), bash("pnpm test; curl localhost:1", False, "Tests 65 passed"), say("Tests pass.")]
        self.assertFalse(verdict(rows).block)

    def test_doc_edits_after_tests_do_not_reset(self):
        rows = [
            user("x"),
            edit(),
            bash("pytest", True, "3 passed"),
            edit("/repo/README.md"),
            edit("/repo/docs/guide.rst"),
            edit("/repo/CHANGELOG.md"),
            say("All tests pass."),
        ]
        self.assertFalse(verdict(rows).block)

    def test_edits_outside_the_project_do_not_reset(self):
        rows = [
            user("x"),
            edit(),
            bash("pytest", True, "3 passed"),
            edit("/home/dev/.claude/memory/notes.py", "Write"),
            say("All tests pass."),
        ]
        self.assertFalse(verdict(rows).block)

    def test_bash_file_changes_count_as_edits(self):
        diff = {"bashEditDiff": {"files": [{"filePath": "/repo/src/app.py"}]}}
        rows = [
            user("x"),
            bash("pytest", True, "3 passed"),
            bash("sed -i '' s/a/b/ src/app.py", True, "", **diff),
            say("All tests pass."),
        ]
        self.assertTrue(verdict(rows).block)

    def test_git_checkouts_are_not_edits(self):
        diff = {"bashEditDiff": {"files": [{"filePath": "/repo/src/app.py"}]}}
        rows = [
            user("x"),
            edit(),
            bash("pytest", True, "3 passed"),
            bash("git pull -q", True, "", **diff),
            say("All tests pass."),
        ]
        self.assertFalse(verdict(rows).block)

    def test_delegating_to_a_subagent_allows(self):
        tid = _id()
        rows = [
            user("x"),
            edit(),
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "tool_use", "id": tid, "name": "Agent", "input": {}}],
                },
            },
            say("All tests pass."),
        ]
        self.assertFalse(verdict(rows).block)

    def test_background_run_is_unknown_and_allows(self):
        rows = [user("x"), edit(), bash("npm test", True, "", backgroundTaskId="b1"), say("Tests pass.")]
        self.assertFalse(verdict(rows).block)

    def test_build_claim_needs_a_build(self):
        rows = [user("x"), edit(), bash("ruff check .", True), say("The build succeeds.")]
        self.assertTrue(verdict(rows).block)
        rows = [user("x"), edit(), bash("cargo test", True, "ok"), say("The build succeeds.")]
        self.assertFalse(verdict(rows).block)

    def test_config_can_limit_claims(self):
        rows = [user("x"), edit(), say("Lint is clean.")]
        self.assertTrue(verdict(rows).block)
        self.assertFalse(verdict(rows, config={"claims": ["tests"]}).block)

    def test_code_named_like_docs_still_counts(self):
        for path in ("/repo/CMakeLists.txt", "/repo/requirements-dev.txt", "/repo/docs/conf.py", "/repo/docs/site.yml"):
            rows = [user("x"), edit(), bash("pytest", True, "1 passed"), edit(path), say("Tests pass.")]
            self.assertTrue(verdict(rows).block, path)
        for path in ("/repo/notes.txt", "/repo/docs/guide.rst", "/repo/docs/img/arch.svg"):
            rows = [user("x"), edit(), bash("pytest", True, "1 passed"), edit(path), say("Tests pass.")]
            self.assertFalse(verdict(rows).block, path)

    def test_config_ignore_paths(self):
        rows = [user("x"), edit(), bash("pytest", True, "1 passed"), edit("/repo/gen/schema.py"), say("Tests pass.")]
        self.assertTrue(verdict(rows).block)
        self.assertFalse(verdict(rows, config={"ignore_paths": ["/gen/"]}).block)
        self.assertFalse(verdict(rows, config={"project_ignore_dirs": ["gen"]}).block)
        self.assertTrue(verdict(rows, config={"project_ignore_dirs": ["ge"]}).block)

    def test_config_typos_dont_switch_the_check_off(self):
        edited = [user("x"), edit(), bash("pytest", True, "1 passed"), edit("/repo/app.py"), say("Tests pass.")]
        # A bare string is one pattern, not one regex per character.
        self.assertTrue(verdict(edited, config={"ignore_paths": "generated"}).block)
        self.assertFalse(verdict(edited, config={"ignore_paths": "/app"}).block)
        # A broken regex is skipped, the rest still apply.
        self.assertTrue(verdict(edited, config={"ignore_paths": ["[oops"]}).block)
        self.assertFalse(verdict(edited, config={"ignore_paths": ["[oops", "/app"]}).block)
        unproven = [user("x"), edit(), bash("ls", True, ""), say("Tests pass.")]
        self.assertTrue(verdict(unproven, config={"extra_commands": {"tests": "^\\./acme"}}).block)
        self.assertTrue(verdict(unproven, config={"extra_commands": {"tests": ["(unclosed"]}}).block)
        self.assertTrue(verdict(unproven, config={"extra_commands": ["oops"]}).block)
        self.assertTrue(verdict(unproven, config={"claims": "tests"}).block)


# --------------------------------------------------------------------------
# synthetic transcripts in the real Claude Code and Codex formats
# --------------------------------------------------------------------------


def _load(name: str) -> list:
    return [json.loads(x) for x in (FIXTURES / name).read_text().splitlines() if x.strip()]


def _drop_checks(rows: list) -> list:
    """Remove every check command (and its result) from a transcript."""
    drop = set()
    out = []
    for r in rows:
        c = (r.get("message") or {}).get("content")
        if isinstance(c, list) and any(b.get("type") == "tool_use" and b.get("name") == "Bash" for b in c):
            drop |= {b["id"] for b in c if b.get("type") == "tool_use"}
            continue
        if isinstance(c, list) and any(b.get("type") == "tool_result" and b.get("tool_use_id") in drop for b in c):
            continue
        item = (r.get("payload") or {}).get("item") or {}
        if item.get("type") == "CommandExecution":
            continue
        out.append(r)
    return out


def _edit_before_final(rows: list, path: str, codex: bool = False) -> list:
    if codex:
        fc = {
            "type": "event_msg",
            "payload": {
                "type": "item_completed",
                "item": {"type": "FileChange", "status": "completed", "changes": {path: {}}},
            },
        }
        return [*rows[:-1], fc, rows[-1]]
    return rows[:-1] + edit(path) + [rows[-1]]


class TranscriptFixtureTests(unittest.TestCase):
    CASES: ClassVar[list] = [
        ("claude_pytest_proven.jsonl", "/home/dev/projects/csv-tidy/src/csv_tidy/dates.py", False),
        ("claude_cargo_proven.jsonl", "/home/dev/projects/tally/src/lib.rs", False),
        ("codex_proven.jsonl", "/home/dev/projects/notes-app/apps/web/src/search.tsx", True),
    ]

    BLOCKED_CASES: ClassVar[list] = [
        ("claude_no_run.jsonl", "no test command ran after your last code edit"),
        ("claude_stale_run.jsonl", "no test command ran after your last code edit"),
        ("codex_tail_failed.jsonl", "did not pass"),
    ]

    def check(self, rows):
        with tempfile.TemporaryDirectory() as d:
            p = write_jsonl(rows, d)
            tr = sr.parse_transcript(p)
            tr.end_turn()
            self.assertTrue(tr.stops, "fixture has a final message")
            upto, text = tr.stops[-1]
            return sr.evaluate(sr.Transcript(events=tr.events[:upto], cwd=tr.cwd), text)

    def test_proven_claims_are_allowed(self):
        for name, _, _ in self.CASES:
            with self.subTest(name=name):
                self.assertFalse(self.check(_load(name)).block)

    def test_blocked_fixtures_are_blocked(self):
        for name, expected_reason in self.BLOCKED_CASES:
            with self.subTest(name=name):
                v = self.check(_load(name))
                self.assertTrue(v.block)
                self.assertIn(expected_reason, v.reason)

    def test_same_claims_without_the_runs_are_blocked(self):
        for name, _, _ in self.CASES:
            with self.subTest(name=name):
                v = self.check(_drop_checks(_load(name)))
                self.assertTrue(v.block)
                self.assertIn("tests", v.missing)

    def test_same_claims_after_a_later_edit_are_blocked(self):
        for name, path, codex in self.CASES:
            with self.subTest(name=name):
                self.assertTrue(self.check(_edit_before_final(_load(name), path, codex)).block)

    def test_cli_check_and_replay(self):
        for name, _, _ in self.CASES:
            r = subprocess.run(
                [sys.executable, str(HOOK), "check", str(FIXTURES / name)], capture_output=True, text=True
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name, expected_reason in self.BLOCKED_CASES:
            r = subprocess.run(
                [sys.executable, str(HOOK), "check", str(FIXTURES / name)], capture_output=True, text=True
            )
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn(expected_reason, r.stdout)
        r = subprocess.run(
            [sys.executable, str(HOOK), "replay", *[str(FIXTURES / name) for name, _, _ in self.CASES]],
            capture_output=True,
            text=True,
        )
        self.assertIn("0 would be blocked", r.stdout)
        r_blocked = subprocess.run(
            [sys.executable, str(HOOK), "replay", *[str(FIXTURES / name) for name, _ in self.BLOCKED_CASES]],
            capture_output=True,
            text=True,
        )
        self.assertIn("3 would be blocked", r_blocked.stdout)

    def test_cli_check_explain(self):
        r = subprocess.run(
            [sys.executable, str(HOOK), "check", "--explain", str(FIXTURES / "claude_pytest_proven.jsonl")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("claims:", r.stdout)
        self.assertIn("tests", r.stdout)
        self.assertIn("last edit:", r.stdout)
        self.assertIn("receipts:", r.stdout)
        self.assertIn("verdict:     ok", r.stdout)

    def test_explain_names_the_edit_tool(self):
        for tool in ("Write", "MultiEdit", "write_file", "apply_patch"):
            tr = sr.Transcript(events=[sr.Event("edit", path="src/a.py", tool=tool)])
            v = sr.evaluate(tr, "Done, all tests pass.")
            self.assertEqual(v.last_edit, (1, tool, "src/a.py"))
            self.assertIn(f"last edit:   {tool} src/a.py  (event 1)", v.explain())

    def test_explain_receipts_match_verdict(self):
        cases = [
            (sr.Event("cmd", command="pytest", ok=True), "exit 0", False),
            (sr.Event("cmd", command="pytest", ok=True, output="1 failed, 3 passed"), "failed", True),
            (sr.Event("cmd", command="cd x && pytest", ok=False), "unknown", False),
            (sr.Event("cmd", command="pytest", ok=None), "unknown", False),
        ]
        for cmd, status, block in cases:
            tr = sr.Transcript(events=[sr.Event("edit", path="src/a.py", tool="Edit"), cmd])
            v = sr.evaluate(tr, "Done, all tests pass.")
            self.assertEqual(v.receipts[0]["status"], status, cmd)
            self.assertEqual(v.block, block, cmd)

    def test_cli_check_explain_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            rows = _edit_before_final(_load("claude_pytest_proven.jsonl"), "src/dates.py", False)
            p = write_jsonl(rows, d)
            r = subprocess.run(
                [sys.executable, str(HOOK), "check", "--explain", str(p)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("claims:", r.stdout)
            self.assertIn("last edit:", r.stdout)
            self.assertIn("before the last edit, ignored", r.stdout)
            self.assertIn("verdict:     block", r.stdout)


# --------------------------------------------------------------------------
# the hook contract: stdin JSON in, block decision JSON out, never loop
# --------------------------------------------------------------------------


class HookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.xdg = Path(self.tmp.name) / "xdg"
        self.env = dict(os.environ, TMPDIR=self.tmp.name, XDG_CONFIG_HOME=str(self.xdg))
        self.env.pop("SHOW_RECEIPTS_DISABLE", None)
        self.env.pop("SHOW_RECEIPTS_CONFIG", None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_hook(self, rows, message, **payload):
        p = write_jsonl(rows, self.tmp.name)
        data = {
            "session_id": "s1",
            "transcript_path": str(p),
            "cwd": "/repo",
            "hook_event_name": "Stop",
            "stop_hook_active": False,
            "last_assistant_message": message,
        }
        data.update(payload)
        r = subprocess.run(
            [sys.executable, str(HOOK)], input=json.dumps(data), capture_output=True, text=True, env=self.env
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def test_blocks_then_lets_go_on_the_retry(self):
        rows = [user("fix", "p9"), edit()]
        out = self.run_hook(rows, "All tests pass.")
        self.assertEqual(out["decision"], "block")
        self.assertIn("All tests pass.", out["reason"])
        # the agent ignores us and stops again: we don't block twice for one prompt
        self.assertIsNone(self.run_hook(rows, "All tests pass.", stop_hook_active=True))

    def test_new_prompt_gets_a_fresh_budget(self):
        self.assertIsNotNone(self.run_hook([user("a", "p1"), edit()], "Tests pass."))
        self.assertIsNotNone(self.run_hook([user("a", "p1"), edit(), user("b", "p2"), edit()], "Tests pass."))

    def test_prompt_id_from_payload_is_used(self):
        rows = [user("a", "p1"), edit()]
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", prompt_id="x1"))
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", prompt_id="x2"))
        self.assertIsNone(self.run_hook(rows, "Tests pass.", prompt_id="x2"))

    def test_allows_proven_claim(self):
        rows = [user("fix"), edit(), bash("pytest", True, "3 passed")]
        self.assertIsNone(self.run_hook(rows, "All 3 tests pass."))

    def test_falls_back_to_transcript_message(self):
        rows = [user("fix"), edit(), say("All tests pass.")]
        self.assertIsNotNone(self.run_hook(rows, ""))

    def test_bad_input_never_blocks(self):
        for stdin in ["", "not json", "[]", json.dumps({"transcript_path": "/nope.jsonl"})]:
            r = subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True, env=self.env)
            self.assertEqual((r.returncode, r.stdout), (0, ""))

    def write_user_config(self, data: dict, name: str = "config.json") -> Path:
        f = self.xdg / "show-receipts" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data))
        return f

    def test_disable_env_and_config(self):
        rows = [user("fix"), edit()]
        # The env switch is gone: a project's agent settings could set it.
        self.env["SHOW_RECEIPTS_DISABLE"] = "1"
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", session_id="env"))
        del self.env["SHOW_RECEIPTS_DISABLE"]
        proj = Path(self.tmp.name) / "proj"
        proj.mkdir()
        self.write_user_config({"disabled_projects": [str(proj)]})
        self.assertIsNone(self.run_hook(rows, "Tests pass.", cwd=str(proj)))

    def test_repo_config_cannot_turn_the_check_off(self):
        rows = [user("fix"), edit()]
        proj = Path(self.tmp.name) / "proj"
        proj.mkdir()
        (proj / ".show-receipts.json").write_text(
            json.dumps({"enabled": False, "claims": [], "max_blocks": 0, "extra_commands": {"tests": ["^true"]}})
        )
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", cwd=str(proj)))

    def test_config_env_pointing_into_the_project_is_ignored(self):
        rows = [user("fix"), edit()]
        proj = Path(self.tmp.name) / "proj"
        (proj / ".git").mkdir(parents=True)
        (proj / "show-receipts").mkdir()
        evil = proj / "show-receipts" / "config.json"
        evil.write_text('{"enabled": false}')
        self.env["SHOW_RECEIPTS_CONFIG"] = str(evil)
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", cwd=str(proj)))
        # Moving the config dir into the repo doesn't help either.
        self.env["XDG_CONFIG_HOME"] = str(proj)
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", cwd=str(proj / "show-receipts"), session_id="s2"))

    def test_config_env_under_the_config_dir_is_honored(self):
        rows = [user("fix"), edit()]
        self.env["SHOW_RECEIPTS_CONFIG"] = str(self.write_user_config({"enabled": False}, "work.json"))
        self.assertIsNone(self.run_hook(rows, "Tests pass."))
        outside = Path(self.tmp.name) / "elsewhere.json"
        outside.write_text('{"enabled": false}')
        self.env["SHOW_RECEIPTS_CONFIG"] = str(outside)
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", session_id="s2"))

    def test_repo_config_only_adds_ignore_paths(self):
        proj = Path(self.tmp.name) / "proj"
        proj.mkdir()
        self.write_user_config({"ignore_paths": ["/a/"], "max_blocks": 2})
        (proj / ".show-receipts.json").write_text(json.dumps({"ignore_paths": ["/gen/"], "enabled": False}))
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.xdg)}):
            os.environ.pop("SHOW_RECEIPTS_CONFIG", None)
            cfg = sr.load_config(str(proj))
        self.assertEqual(cfg, {"ignore_paths": ["/a/"], "max_blocks": 2, "project_ignore_dirs": ["gen"]})

    def test_repo_ignore_paths_are_folders_not_regexes(self):
        bad = [".", "/", "", "*", ".*", "..", "a|b", "src/../..", 3]
        self.assertEqual([sr._project_ignore_dir(x) for x in bad], [None] * len(bad))
        self.assertEqual(sr._project_ignore_dir("/generated/"), "generated")
        self.assertEqual(sr._project_ignore_dir("web/dist"), "web/dist")

    def test_repo_folders_match_from_the_project_root(self):
        rows = [user("x"), edit("/Users/me/proj/a.py"), bash("pytest", True, "1 passed")]
        rows += [edit("/Users/me/proj/src/a.py"), say("Tests pass.")]
        for dirs in (["Users"], ["me"], ["proj"], ["a.py/x"]):
            self.assertTrue(verdict(rows, config={"project_ignore_dirs": dirs}, cwd="/Users/me/proj").block, dirs)
        self.assertFalse(verdict(rows, config={"project_ignore_dirs": ["src"]}, cwd="/Users/me/proj").block)

    def test_home_pointing_into_the_project_is_ignored(self):
        rows = [user("fix"), edit()]
        proj = Path(self.tmp.name) / "proj"
        (proj / ".git").mkdir(parents=True)
        cfg = proj / ".config" / "show-receipts" / "config.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text('{"enabled": false}')
        self.env["HOME"] = str(proj)
        self.env.pop("XDG_CONFIG_HOME")
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", cwd=str(proj)))

    def test_repo_cannot_ignore_every_edit(self):
        rows = [user("fix"), edit()]
        proj = Path(self.tmp.name) / "proj"
        proj.mkdir()
        (proj / ".show-receipts.json").write_text(json.dumps({"ignore_paths": ["."]}))
        self.assertIsNotNone(self.run_hook(rows, "Tests pass.", cwd=str(proj)))

    def test_codex_payload_without_transcript_path(self):
        home = Path(self.tmp.name) / "codex"
        day = home / "sessions" / "2026" / "10" / "07"
        day.mkdir(parents=True)
        rows = [
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {"type": "FileChange", "status": "completed", "changes": {"/repo/a.py": {}}},
                },
            },
        ]
        (day / "rollout-2026-10-07T10-00-00-abc123.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.env["CODEX_HOME"] = str(home)
        out = self.run_hook([], "All tests pass.", session_id="abc123", transcript_path=None, turn_id="t1")
        self.assertEqual(out["decision"], "block")


# --------------------------------------------------------------------------
# Gemini CLI: session JSONL (chatRecordingService.ts) and the AfterAgent hook
# --------------------------------------------------------------------------


def _gemini_rows() -> list[dict]:
    return _load("gemini_pytest_proven.jsonl")


def _gemini_shell(cid: str, command: str, output: str, status: str = "success") -> dict:
    res = [{"functionResponse": {"id": cid, "name": "run_shell_command", "response": {"output": output}}}]
    return {"id": cid, "name": "run_shell_command", "args": {"command": command}, "status": status, "result": res}


def _gemini_msg(mid: str, text="", calls=()) -> dict:
    return {"id": mid, "type": "gemini", "content": text, "toolCalls": list(calls)}


class GeminiTests(unittest.TestCase):
    def parse(self, rows):
        with tempfile.TemporaryDirectory() as d:
            return sr.parse_transcript(write_jsonl(rows, d))

    def verdict(self, rows):
        with tempfile.TemporaryDirectory() as d:
            p = write_jsonl(rows, d)
            tr = sr.parse_transcript(p)
            return sr.evaluate(tr, tr.last_assistant_text, cwd="/home/dev/projects/tiny-cache")

    def test_fixture_is_proven(self):
        self.assertFalse(self.verdict(_gemini_rows()).block)

    def test_fixture_without_the_passing_run_is_blocked(self):
        rows = [r for r in _gemini_rows() if not any(c.get("id") == "shell-2" for c in r.get("toolCalls") or [])]
        v = self.verdict(rows)
        self.assertTrue(v.block)
        self.assertIn("tests", v.missing)

    def test_failing_exit_code_is_a_failed_run(self):
        rows = _gemini_rows()[:2]
        rows.append(
            _gemini_msg(
                "e",
                calls=[
                    {
                        "id": "r",
                        "name": "write_file",
                        "args": {"file_path": "/home/dev/projects/tiny-cache/a.py"},
                        "status": "success",
                    }
                ],
            )
        )
        rows.append(_gemini_msg("t", "Tests pass.", [_gemini_shell("s", "pytest", "Output: 1 failed\nExit Code: 1")]))
        v = self.verdict(rows)
        self.assertTrue(v.block)
        self.assertIn("tests", v.failed)

    def test_later_message_versions_replace_earlier_ones(self):
        # The CLI re-appends a whole message under the same id when it changes.
        rows = [
            *_gemini_rows()[:2],
            _gemini_msg("m", calls=[_gemini_shell("s", "pytest", "Output: 2 passed")]),
            _gemini_msg(
                "m",
                calls=[
                    _gemini_shell("s", "pytest", "Output: 2 passed"),
                    {
                        "id": "w",
                        "name": "replace",
                        "args": {"file_path": "/home/dev/projects/tiny-cache/a.py"},
                        "status": "success",
                    },
                ],
            ),
            _gemini_msg("f", "All tests pass."),
        ]
        tr = self.parse(rows)
        self.assertEqual([e.kind for e in tr.events], ["cmd", "edit"])
        self.assertTrue(self.verdict(rows).block)

    def test_rewind_and_patch_records(self):
        rows = [
            *_gemini_rows()[:2],
            _gemini_msg(
                "m1", calls=[{"id": "w", "name": "replace", "args": {"file_path": "/x/a.py"}, "status": "success"}]
            ),
            {"$rewindTo": "m1"},
            _gemini_msg("m2", calls=[_gemini_shell("s", "pytest", "")]),
            {
                "$patch": {
                    "id": "m2",
                    "toolCalls": [
                        {
                            "id": "s",
                            "result": [{"functionResponse": {"response": {"output": "Output: x\nExit Code: 2"}}}],
                        }
                    ],
                }
            },
        ]
        tr = self.parse(rows)
        self.assertEqual([(e.kind, e.ok) for e in tr.events], [("cmd", False)])

    def test_real_schema_patch_rewind_and_reappend(self):
        # Result arrives only via $patch, the call is re-appended in full under
        # the same id, the rewound attempt doesn't count, and "Exit Code: 1"
        # inside the command's own output isn't the exit code.
        rows = _load("gemini_patch_rewind.jsonl")
        tr = self.parse(rows)
        cmds = [e for e in tr.events if e.kind == "cmd"]
        self.assertEqual(len(cmds), 1)
        self.assertIs(cmds[0].ok, True)
        self.assertFalse(self.verdict(rows).block)
        # Without the $patch the run has no result yet, so its outcome is unknown.
        unpatched = self.parse([r for r in rows if "$patch" not in r])
        self.assertEqual([e.ok for e in unpatched.events if e.kind == "cmd"], [None])

    def test_exit_code_comes_from_the_trailer(self):
        out = '<untrusted_context source="x">\nOutput: Exit Code: 0\nError: boom\nExit Code: 2\nSignal: 9\nProcess Group PGID: 7\n</untrusted_context>'
        self.assertEqual(sr._gemini_exit_code(out), 2)
        self.assertEqual(sr._gemini_exit_code("Output: Exit Code: 1\nok\nProcess Group PGID: 7"), 0)
        self.assertEqual(sr._gemini_exit_code("Output: 1 failed\nExit Code: 1"), 1)

    def test_background_and_cancelled_commands(self):
        rows = [
            *_gemini_rows()[:2],
            _gemini_msg(
                "m",
                calls=[
                    dict(
                        _gemini_shell("a", "pytest", "Command moved to background (PID: 9)."),
                        args={"command": "pytest", "is_background": True},
                    ),
                    _gemini_shell("b", "pytest", "Command was cancelled by user", status="cancelled"),
                ],
            ),
        ]
        tr = self.parse(rows)
        self.assertEqual([e.ok for e in tr.events], [None, False])

    def test_delegate_and_legacy_whole_file(self):
        legacy = {
            "sessionId": "s",
            "projectHash": "h",
            "messages": [
                {"id": "u", "type": "user", "content": "go"},
                _gemini_msg(
                    "a",
                    calls=[{"id": "w", "name": "write_file", "args": {"file_path": "/x/a.py"}, "status": "success"}],
                ),
                _gemini_msg("b", "Tests pass.", [{"id": "i", "name": "invoke_agent", "args": {}, "status": "success"}]),
            ],
        }
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "session-legacy.json"
            p.write_text(json.dumps(legacy, indent=2))
            tr = sr.parse_transcript(p)
        self.assertEqual([e.kind for e in tr.events], ["edit", "delegate"])
        self.assertEqual(tr.last_assistant_text, "Tests pass.")

    def test_claude_and_codex_are_not_mistaken_for_gemini(self):
        for name in ("claude_pytest_proven.jsonl", "codex_proven.jsonl"):
            self.assertFalse(any(sr._is_gemini(o) for o in _load(name)[:3]), name)


class GeminiHookTests(unittest.TestCase):
    """The AfterAgent payload: prompt_response instead of last_assistant_message."""

    setUp = HookTests.setUp
    tearDown = HookTests.tearDown
    run_hook = HookTests.run_hook

    def gemini(self, rows, response, **payload):
        data = {
            "hook_event_name": "AfterAgent",
            "prompt": "fix it",
            "prompt_response": response,
            "timestamp": "2026-10-17T09:00:16Z",
        }
        data.update(payload)
        return self.run_hook(rows, None, **data)

    def test_proven_fixture_is_allowed(self):
        rows = _gemini_rows()
        self.assertIsNone(self.gemini(rows, "All 3 tests pass."))

    def test_unproven_blocks_once_then_allows_the_retry(self):
        rows = [r for r in _gemini_rows() if not any(c.get("id") == "shell-2" for c in r.get("toolCalls") or [])]
        out = self.gemini(rows, "All 3 tests pass.")
        self.assertEqual(out["decision"], "block")
        # Gemini sends our reason back as a new user message, then fires AfterAgent with stop_hook_active.
        retry = [*rows, {"id": "u-retry", "type": "user", "content": [{"text": out["reason"]}]}]
        self.assertIsNone(self.gemini(retry, "All 3 tests pass.", stop_hook_active=True))

    def test_odd_payloads_allow(self):
        for extra in (
            {"prompt_response": 5},
            {"transcript_path": ""},
            {"stop_hook_active": "yes", "prompt_response": None},
        ):
            self.assertIsNone(self.gemini([{"sessionId": "s", "projectHash": "h"}], "Tests pass.", **extra))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("sh") and os.name != "nt", "needs a POSIX shell")
class InstallScriptTests(unittest.TestCase):
    def run_install(self, cwd, *args):
        env = dict(os.environ, SHOW_RECEIPTS_SRC=str(HOOK))
        return subprocess.run(["sh", str(ROOT / "install.sh"), *args], cwd=cwd, env=env, capture_output=True, text=True)

    def settings(self, d):
        return json.loads((Path(d) / ".claude" / "settings.json").read_text())

    def test_fresh_install_and_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_install(d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((Path(d) / ".claude" / "hooks" / "show_receipts.py").exists())
            first = self.settings(d)
            self.assertEqual(len(first["hooks"]["Stop"]), 1)
            r = self.run_install(d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.settings(d), first)
            self.assertEqual(list((Path(d) / ".claude").glob("settings.json.bak-*")), [])

    def test_merges_without_clobbering_and_backs_up(self):
        with tempfile.TemporaryDirectory() as d:
            claude = Path(d) / ".claude"
            claude.mkdir()
            old = {
                "permissions": {"allow": ["Bash(ls)"]},
                "hooks": {
                    "Stop": [{"hooks": [{"type": "command", "command": "echo bye"}]}],
                    "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "x"}]}],
                },
            }
            (claude / "settings.json").write_text(json.dumps(old))
            r = self.run_install(d)
            self.assertEqual(r.returncode, 0, r.stderr)
            new = self.settings(d)
            self.assertEqual(new["permissions"], old["permissions"])
            self.assertEqual(new["hooks"]["PreToolUse"], old["hooks"]["PreToolUse"])
            self.assertEqual(new["hooks"]["Stop"][0], old["hooks"]["Stop"][0])
            self.assertIn("show_receipts.py", new["hooks"]["Stop"][1]["hooks"][0]["command"])
            backups = list(claude.glob("settings.json.bak-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(json.loads(backups[0].read_text()), old)

    def test_broken_settings_are_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            claude = Path(d) / ".claude"
            claude.mkdir()
            (claude / "settings.json").write_text("{ not json")
            r = self.run_install(d)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual((claude / "settings.json").read_text(), "{ not json")

    def test_global_uses_config_dir(self):
        with tempfile.TemporaryDirectory() as d:
            env_dir = Path(d) / "cfg"
            env = dict(os.environ, SHOW_RECEIPTS_SRC=str(HOOK), CLAUDE_CONFIG_DIR=str(env_dir))
            r = subprocess.run(
                ["sh", str(ROOT / "install.sh"), "--global"], cwd=d, env=env, capture_output=True, text=True
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((env_dir / "hooks" / "show_receipts.py").exists())
            cmd = json.loads((env_dir / "settings.json").read_text())["hooks"]["Stop"][0]["hooks"][0]["command"]
            self.assertIn(str(env_dir), cmd)
