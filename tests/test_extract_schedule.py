import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidTag
import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

import extract_schedule as es  # noqa: E402


def _create_month_sheet(
    wb: openpyxl.Workbook,
    title: str,
    people: list[str],
    entries: dict[tuple[str, int], tuple[str, str, object]],
    weekdays: dict[int, str] | None = None,
) -> None:
    """テスト用の月間予定表シートを作成する。"""
    ws = wb.create_sheet(title=title)
    ws.cell(row=1, column=1, value="トピック1")
    ws.cell(row=2, column=1, value="トピック2")

    for day in range(1, 32):
        col = es.DAY_START_COLUMN_INDEX + day - 1
        ws.cell(row=3, column=col, value=day)
        if weekdays and day in weekdays:
            ws.cell(row=4, column=col, value=weekdays[day])

    for idx, name in enumerate(people):
        start_row = es.FIRST_DATA_ROW + idx * es.ROWS_PER_PERSON
        ws.cell(row=start_row, column=es.NAME_COLUMN_INDEX, value=name)

    for (person_name, day), (title_val, detail_val, vehicle_val) in entries.items():
        person_idx = people.index(person_name)
        start_row = es.FIRST_DATA_ROW + person_idx * es.ROWS_PER_PERSON
        col = es.DAY_START_COLUMN_INDEX + day - 1
        ws.cell(row=start_row, column=col, value=title_val)
        ws.cell(row=start_row + 1, column=col, value=detail_val)
        ws.cell(row=start_row + 2, column=col, value=vehicle_val)


class TestExtractSchedule(unittest.TestCase):
    def test_parse_base_date(self) -> None:
        self.assertEqual(es.parse_base_date("2026-12-17"), date(2026, 12, 17))
        self.assertEqual(es.parse_base_date("2026/12/17"), date(2026, 12, 17))
        self.assertEqual(es.parse_base_date(None), date.today())
        with self.assertRaises(ValueError):
            es.parse_base_date("20261217")

    def test_build_target_dates_default_nine_days(self) -> None:
        dates = es.build_target_dates(date(2026, 12, 17))
        self.assertEqual(len(dates), 9)
        self.assertEqual(dates[0], date(2026, 12, 16))
        self.assertEqual(dates[1], date(2026, 12, 17))
        self.assertEqual(dates[-1], date(2026, 12, 24))

    def test_find_month_sheet_dash_variants(self) -> None:
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        wb.create_sheet("2026年12月ー予定表")
        wb.create_sheet("2027年01月-予定表")
        wb.create_sheet("2027年02月－予定表")

        self.assertIsNotNone(es.find_month_sheet(wb, 2026, 12))
        self.assertIsNotNone(es.find_month_sheet(wb, 2027, 1))
        self.assertIsNotNone(es.find_month_sheet(wb, 2027, 2))
        self.assertIsNone(es.find_month_sheet(wb, 2027, 3))
        wb.close()

    def test_extract_cross_month_and_empty_entries(self) -> None:
        wb = openpyxl.Workbook()
        wb.remove(wb.active)

        _create_month_sheet(
            wb,
            "2026年12月ー予定表",
            people=["佐藤", "鈴木"],
            entries={
                ("佐藤", 31): ("年末配送", "08:00 発", 1234.0),
            },
            weekdays={30: "水", 31: "木"},
        )
        _create_month_sheet(
            wb,
            "2027年01月ー予定表",
            people=["佐藤", "鈴木"],
            entries={
                ("鈴木", 2): ("初荷便", "09:30 積込\n横浜行き", "5678"),
            },
            weekdays={1: "金", 2: "土"},
        )

        fixed_now = datetime(2026, 12, 30, 10, 0, tzinfo=timezone(timedelta(hours=9)))
        result = es.extract_schedule_data(
            wb,
            base_date=date(2026, 12, 30),
            generated_at=fixed_now,
        )
        wb.close()

        self.assertEqual(result["base_date"], "2026-12-30")
        self.assertEqual(len(result["days"]), 9)

        day_by_date = {d["date"]: d for d in result["days"]}
        self.assertTrue(day_by_date["2026-12-30"]["is_base_date"])
        self.assertEqual(day_by_date["2026-12-31"]["weekday"], "木")

        sato_dec31 = next(s for s in day_by_date["2026-12-31"]["schedules"] if s["name"] == "佐藤")
        self.assertEqual(sato_dec31["title"], "年末配送")
        self.assertEqual(sato_dec31["detail"], "08:00 発")
        self.assertEqual(sato_dec31["vehicle"], "1234")
        self.assertTrue(sato_dec31["has_schedule"])

        suzuki_dec31 = next(s for s in day_by_date["2026-12-31"]["schedules"] if s["name"] == "鈴木")
        self.assertFalse(suzuki_dec31["has_schedule"])

        suzuki_jan2 = next(s for s in day_by_date["2027-01-02"]["schedules"] if s["name"] == "鈴木")
        self.assertEqual(suzuki_jan2["title"], "初荷便")
        self.assertEqual(suzuki_jan2["detail"], "09:30 積込\n横浜行き")
        self.assertEqual(suzuki_jan2["vehicle"], "5678")
        self.assertTrue(suzuki_jan2["has_schedule"])

    def test_missing_sheet_does_not_fail(self) -> None:
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        _create_month_sheet(wb, "2026年12月ー予定表", people=["田中"], entries={})

        result = es.extract_schedule_data(wb, base_date=date(2026, 12, 30))
        wb.close()

        day_jan1 = next(d for d in result["days"] if d["date"] == "2027-01-01")
        self.assertFalse(day_jan1["sheet_found"])
        self.assertEqual(day_jan1["weekday"], "金")
        self.assertEqual(day_jan1["schedules"], [])

    def test_cli_end_to_end_local_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            excel_path = tmp_path / "sample.xlsx"
            output_path = tmp_path / "out" / "schedule.json"

            wb = openpyxl.Workbook()
            wb.remove(wb.active)
            _create_month_sheet(
                wb,
                "2026年12月ー予定表",
                people=["高橋"],
                entries={("高橋", 17): ("定期便", "本社〜千葉", "8899")},
            )
            wb.save(excel_path)
            wb.close()

            exit_code = es.main(
                [
                    "--file",
                    str(excel_path),
                    "--date",
                    "2026-12-17",
                    "--plain",
                    "--output",
                    str(output_path),
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertTrue(output_path.exists())

            loaded = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["base_date"], "2026-12-17")
            self.assertEqual(len(loaded["days"]), 9)
            base_day = next(d for d in loaded["days"] if d["is_base_date"])
            self.assertEqual(base_day["schedules"][0]["vehicle"], "8899")

    def test_encrypt_decrypt_roundtrip_and_wrong_passcode(self) -> None:
        sample = {
            "generated_at": "2026-12-17T16:00:00+09:00",
            "base_date": "2026-12-17",
            "days": [{"date": "2026-12-17", "schedules": [{"name": "高橋", "title": "東京便"}]}],
        }
        envelope = es.encrypt_schedule_payload(sample, passcode="secret-pass-123", iterations=10_000)
        self.assertEqual(envelope["kdf"], "PBKDF2-SHA256")
        self.assertNotIn("高橋", json.dumps(envelope, ensure_ascii=False))

        decrypted = es.decrypt_schedule_payload(envelope, passcode="secret-pass-123")
        self.assertEqual(decrypted, sample)

        with self.assertRaises(InvalidTag):
            es.decrypt_schedule_payload(envelope, passcode="wrong-pass")

    def test_cli_encrypted_output_and_missing_passcode(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            excel_path = tmp_path / "sample.xlsx"
            output_path = tmp_path / "out" / "schedule.enc.json"

            wb = openpyxl.Workbook()
            wb.remove(wb.active)
            _create_month_sheet(
                wb,
                "2026年12月ー予定表",
                people=["高橋"],
                entries={("高橋", 17): ("定期便", "本社〜千葉", "8899")},
            )
            wb.save(excel_path)
            wb.close()

            # パスコード未指定・--plain なしはエラー終了
            missing_code = es.main(
                [
                    "--file",
                    str(excel_path),
                    "--date",
                    "2026-12-17",
                    "--passcode",
                    "",
                    "--output",
                    str(output_path),
                ]
            )
            self.assertEqual(missing_code, 1)

            ok_code = es.main(
                [
                    "--file",
                    str(excel_path),
                    "--date",
                    "2026-12-17",
                    "--passcode",
                    "test-pass-999",
                    "--output",
                    str(output_path),
                ]
            )
            self.assertEqual(ok_code, 0)
            envelope = json.loads(output_path.read_text(encoding="utf-8"))
            restored = es.decrypt_schedule_payload(envelope, "test-pass-999")
            self.assertEqual(restored["base_date"], "2026-12-17")


if __name__ == "__main__":
    unittest.main()
