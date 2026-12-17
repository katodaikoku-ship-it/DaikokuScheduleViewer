#!/usr/bin/env python3
"""
大黒予定（Excel）から基準日前後のスケジュールを抽出し、PWA用暗号化JSONを出力するスクリプト。

使用方法:
    python extract_schedule.py
    python extract_schedule.py --date 2026-12-17 --passcode <パスコード>
    python extract_schedule.py --file path/to/schedule.xlsx --plain
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import openpyxl
import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from dotenv import load_dotenv
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

JA_WEEKDAYS = ("月", "火", "水", "木", "金", "土", "日")
NAME_COLUMN_INDEX = 3  # C列
FIRST_DATA_ROW = 5
ROWS_PER_PERSON = 3
DAY_START_COLUMN_INDEX = 5  # E列 = 1日
WEEKDAY_HEADER_ROW = 4
PBKDF2_ITERATIONS = 200_000
SALT_BYTES = 16
IV_BYTES = 12
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def parse_base_date(date_str: str | None) -> date:
    """基準日文字列（YYYY-MM-DD または YYYY/MM/DD）を date に変換する。省略時は当日。"""
    if not date_str:
        return date.today()

    normalized = date_str.strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(normalized, fmt).date()
        except ValueError:
            continue

    raise ValueError(
        f"無効な日付形式です: '{date_str}' (YYYY-MM-DD または YYYY/MM/DD で指定してください)"
    )


def build_target_dates(
    base_date: date, days_before: int = 1, days_after: int = 7
) -> list[date]:
    """基準日から前 days_before 日〜先 days_after 日の連続日付リストを生成する。"""
    if days_before < 0 or days_after < 0:
        raise ValueError("days_before と days_after は 0 以上を指定してください")
    return [
        base_date + timedelta(days=offset)
        for offset in range(-days_before, days_after + 1)
    ]


def _append_download_param(url: str) -> str:
    """OneDrive 共有 URL に download=1 パラメータを付与する。"""
    if "download=1" in url:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}download=1"


def _fetch_excel_to_temp(session: requests.Session, url: str) -> Path | None:
    """指定 URL から Excel を一時ファイルへ保存する。HTML 応答時は None を返す。"""
    response = session.get(url, allow_redirects=True, timeout=30)
    response.raise_for_status()

    content_type = response.headers.get("Content-Type", "").lower()
    if "text/html" in content_type:
        return None

    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp.write(response.content)
        return Path(tmp.name)


def download_excel_from_onedrive(url: str, output_path: Path) -> None:
    """OneDrive 共有 URL から Excel ファイルをダウンロードして output_path に保存する。"""
    if not url.strip():
        raise ValueError("Excel の URL が空です")

    download_url = _append_download_param(url.strip())
    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})

        temp_file = _fetch_excel_to_temp(session, download_url)
        if temp_file is None:
            temp_file = _fetch_excel_to_temp(session, url.strip())

        if temp_file is None:
            raise RuntimeError(
                "OneDrive から HTML ページが返されました。URL の共有設定や認証要件を確認するか、"
                "--file オプションでローカル Excel ファイルを指定してください。"
            )

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(temp_file, output_path)
        finally:
            temp_file.unlink(missing_ok=True)


def find_month_sheet(workbook: Workbook, year: int, month: int) -> Worksheet | None:
    """'yyyy年mm月ー予定表' 形式（記号ゆれ許容）のシートを検索する。"""
    pattern = re.compile(rf"{year}年{month:02d}月[ー－―\-]?予定表")
    for sheet_name in workbook.sheetnames:
        if pattern.search(sheet_name):
            return workbook[sheet_name]
    return None


def normalize_cell_text(value: Any) -> str:
    """セルの値を表示用文字列へ正規化する。"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return (
            value.strftime("%Y-%m-%d %H:%M")
            if (value.hour or value.minute)
            else value.strftime("%Y-%m-%d")
        )
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def extract_people_from_sheet(sheet: Worksheet) -> list[tuple[int, str]]:
    """シートの C 列（5行目から3行単位）から (開始行番号, 名前) の一覧を抽出する。"""
    people: list[tuple[int, str]] = []
    row = FIRST_DATA_ROW
    while row <= sheet.max_row:
        raw_name = sheet.cell(row=row, column=NAME_COLUMN_INDEX).value
        name = normalize_cell_text(raw_name)
        if not name:
            break
        people.append((row, name))
        row += ROWS_PER_PERSON
    return people


def get_day_column(day: int) -> int:
    """日（1〜31）に対応する列インデックスを返す（E列=5）。"""
    if not 1 <= day <= 31:
        raise ValueError(f"不正な日です: {day}")
    return DAY_START_COLUMN_INDEX + day - 1


def resolve_weekday(target_date: date, sheet: Worksheet | None, col: int) -> str:
    """シート4行目の曜日文字列を取得し、空や不正な場合は日付から算出した曜日を返す。"""
    if sheet is not None:
        raw_weekday = normalize_cell_text(
            sheet.cell(row=WEEKDAY_HEADER_ROW, column=col).value
        )
        if raw_weekday:
            for wd in JA_WEEKDAYS:
                if wd in raw_weekday:
                    return wd
    return JA_WEEKDAYS[target_date.weekday()]


def extract_schedule_data(
    workbook: Workbook,
    base_date: date,
    days_before: int = 1,
    days_after: int = 7,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Workbook から対象期間の予定データを抽出し、PWA 向け辞書構造を返す。"""
    target_dates = build_target_dates(base_date, days_before=days_before, days_after=days_after)
    sheet_cache: dict[tuple[int, int], Worksheet | None] = {}
    people_cache: dict[tuple[int, int], list[tuple[int, str]]] = {}

    days_output: list[dict[str, Any]] = []
    for target_date in target_dates:
        ym_key = (target_date.year, target_date.month)
        if ym_key not in sheet_cache:
            sheet = find_month_sheet(workbook, target_date.year, target_date.month)
            sheet_cache[ym_key] = sheet
            people_cache[ym_key] = extract_people_from_sheet(sheet) if sheet is not None else []
        else:
            sheet = sheet_cache[ym_key]

        col = get_day_column(target_date.day)
        weekday = resolve_weekday(target_date, sheet, col)

        schedules: list[dict[str, Any]] = []
        if sheet is not None:
            for person_row, person_name in people_cache[ym_key]:
                title = normalize_cell_text(sheet.cell(row=person_row, column=col).value)
                detail = normalize_cell_text(sheet.cell(row=person_row + 1, column=col).value)
                vehicle = normalize_cell_text(sheet.cell(row=person_row + 2, column=col).value)
                has_schedule = bool(title or detail or vehicle)
                schedules.append(
                    {
                        "name": person_name,
                        "title": title,
                        "detail": detail,
                        "vehicle": vehicle,
                        "has_schedule": has_schedule,
                    }
                )
        else:
            print(
                f"警告: {target_date.year}年{target_date.month:02d}月のシートが見つかりません",
                file=sys.stderr,
            )

        days_output.append(
            {
                "date": target_date.isoformat(),
                "label": f"{target_date.month}/{target_date.day}",
                "weekday": weekday,
                "is_base_date": target_date == base_date,
                "sheet_found": sheet is not None,
                "schedules": schedules,
            }
        )

    timestamp = generated_at or datetime.now().astimezone()
    return {
        "generated_at": timestamp.isoformat(timespec="seconds"),
        "base_date": base_date.isoformat(),
        "days": days_output,
    }


def extract_from_excel_path(
    excel_path: Path,
    base_date: date,
    days_before: int = 1,
    days_after: int = 7,
) -> dict[str, Any]:
    """ローカル Excel ファイルを開いて予定データを抽出する。"""
    with excel_path.open("rb") as excel_file:
        workbook = openpyxl.load_workbook(excel_file, data_only=True)
        try:
            return extract_schedule_data(
                workbook,
                base_date=base_date,
                days_before=days_before,
                days_after=days_after,
            )
        finally:
            workbook.close()


def derive_aes_key(
    passcode: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS
) -> bytes:
    """PBKDF2-HMAC-SHA256 でパスコードから 256-bit AES 鍵を導出する。"""
    if not passcode:
        raise ValueError("パスコードが空です")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(passcode.encode("utf-8"))


def encrypt_schedule_payload(
    data: dict[str, Any],
    passcode: str,
    iterations: int = PBKDF2_ITERATIONS,
) -> dict[str, Any]:
    """スケジュール辞書を AES-256-GCM で暗号化した JSON エンベロープを返す。"""
    salt = os.urandom(SALT_BYTES)
    iv = os.urandom(IV_BYTES)
    key = derive_aes_key(passcode, salt, iterations=iterations)
    plaintext = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(iv, plaintext, None)
    return {
        "version": 1,
        "kdf": "PBKDF2-SHA256",
        "iterations": iterations,
        "salt": base64.b64encode(salt).decode("ascii"),
        "iv": base64.b64encode(iv).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }


def decrypt_schedule_payload(envelope: dict[str, Any], passcode: str) -> dict[str, Any]:
    """暗号化エンベロープを復号して元のスケジュール辞書を返す。"""
    salt = base64.b64decode(envelope["salt"])
    iv = base64.b64decode(envelope["iv"])
    ciphertext = base64.b64decode(envelope["ciphertext"])
    iterations = int(envelope["iterations"])
    key = derive_aes_key(passcode, salt, iterations=iterations)
    plaintext = AESGCM(key).decrypt(iv, ciphertext, None)
    return json.loads(plaintext.decode("utf-8"))


def write_schedule_json(data: dict[str, Any], output_path: Path) -> None:
    """スケジュールデータ（暗号化済みまたは平文）を UTF-8 JSON として保存する。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    project_root = Path(__file__).resolve().parent.parent
    default_encrypted_output = project_root / "pwa" / "data" / "schedule.enc.json"

    parser = argparse.ArgumentParser(
        description="大黒予定（Excel）から指定基準日前後の予定を抽出し、PWA用暗号化JSONを出力します。"
    )
    parser.add_argument(
        "--date",
        "-d",
        default=None,
        help="基準日 (YYYY-MM-DD または YYYY/MM/DD)。省略時は当日。",
    )
    parser.add_argument(
        "--days-before",
        type=int,
        default=1,
        help="基準日より前に取得する日数（デフォルト: 1）",
    )
    parser.add_argument(
        "--days-after",
        type=int,
        default=7,
        help="基準日より先に取得する日数（デフォルト: 7）",
    )
    parser.add_argument(
        "--file",
        "-f",
        type=Path,
        default=None,
        help="ローカルの Excel ファイルパス（指定時は OneDrive ダウンロードを行いません）",
    )
    parser.add_argument(
        "--excel-url",
        default=None,
        help="OneDrive 上の Excel 共有 URL（省略時は環境変数 DAIKOKU_EXCEL_URL を使用）",
    )
    parser.add_argument(
        "--passcode",
        "-p",
        default=None,
        help="暗号化パスコード（省略時は環境変数 DAIKOKU_PASSCODE を使用）",
    )
    parser.add_argument(
        "--plain",
        action="store_true",
        help="暗号化せず平文JSONを出力します（ローカル検証専用）",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help=f"出力先 JSON パス（デフォルト: {default_encrypted_output}）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    backend_dir = Path(__file__).resolve().parent
    project_root = backend_dir.parent
    load_dotenv(backend_dir / ".env")
    load_dotenv(project_root / ".env")

    args = parse_args(argv)

    try:
        base_date = parse_base_date(args.date)
    except ValueError as err:
        print(f"エラー: {err}", file=sys.stderr)
        return 1

    passcode = args.passcode if args.passcode is not None else os.getenv("DAIKOKU_PASSCODE", "")
    if not args.plain and not passcode:
        print(
            "エラー: 暗号化用パスコードが設定されていません。"
            "backend/.env の DAIKOKU_PASSCODE を設定するか、--passcode を指定してください"
            "（ローカル検証のみ --plain が利用できます）。",
            file=sys.stderr,
        )
        return 1

    output_env = os.getenv("OUTPUT_JSON_PATH")
    if args.output is not None:
        output_path = args.output
    elif args.plain:
        output_path = project_root / "pwa" / "data" / "schedule.json"
    elif output_env:
        env_path = Path(output_env)
        output_path = env_path if env_path.is_absolute() else (backend_dir / env_path).resolve()
    else:
        output_path = project_root / "pwa" / "data" / "schedule.enc.json"

    temp_download_path: Path | None = None
    try:
        if args.file is not None:
            excel_path = args.file
            if not excel_path.exists():
                print(f"エラー: ファイルが見つかりません: {excel_path}", file=sys.stderr)
                return 1
        else:
            excel_url = args.excel_url or os.getenv("DAIKOKU_EXCEL_URL", "")
            if not excel_url:
                print(
                    "エラー: --file または --excel-url（もしくは DAIKOKU_EXCEL_URL 環境変数）を指定してください。",
                    file=sys.stderr,
                )
                return 1
            with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
                temp_download_path = Path(tmp.name)
            download_excel_from_onedrive(excel_url, temp_download_path)
            excel_path = temp_download_path

        schedule_data = extract_from_excel_path(
            excel_path,
            base_date=base_date,
            days_before=args.days_before,
            days_after=args.days_after,
        )
        if args.plain:
            output_payload = schedule_data
            mode_label = "平文"
        else:
            output_payload = encrypt_schedule_payload(schedule_data, passcode=passcode)
            mode_label = "暗号化"
            # 同じディレクトリに過去の平文 schedule.json が残っていた場合は削除する
            plain_sibling = output_path.parent / "schedule.json"
            if plain_sibling != output_path:
                plain_sibling.unlink(missing_ok=True)

        write_schedule_json(output_payload, output_path)
        print(
            f"出力完了（{mode_label}）: {output_path} "
            f"(基準日: {schedule_data['base_date']}, 日数: {len(schedule_data['days'])}日分)"
        )
        return 0
    except Exception as err:
        print(f"エラー: {err}", file=sys.stderr)
        return 1
    finally:
        if temp_download_path is not None:
            temp_download_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
