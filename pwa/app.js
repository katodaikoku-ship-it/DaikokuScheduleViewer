(() => {
  "use strict";

  const STORAGE_SELECTED_KEY = "daikoku_selected_person_key";
  const STORAGE_FILTER_ONLY_KEY = "daikoku_filter_only_scheduled";
  const DATA_URL = "./data/schedule.json";

  const state = {
    payload: null,
    selectedDate: null,
    selectedKey: localStorage.getItem(STORAGE_SELECTED_KEY) || null,
    onlyScheduled: localStorage.getItem(STORAGE_FILTER_ONLY_KEY) === "true"
  };

  const els = {
    metaStatus: document.getElementById("meta-status"),
    filterToggle: document.getElementById("filter-toggle"),
    refreshBtn: document.getElementById("refresh-btn"),
    dateList: document.getElementById("date-list"),
    nameList: document.getElementById("name-list"),
    personCount: document.getElementById("person-count"),
    detailContent: document.getElementById("detail-content")
  };

  function formatGeneratedAt(isoString) {
    if (!isoString) return "";
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return isoString;
    const month = d.getMonth() + 1;
    const day = d.getDate();
    const hours = String(d.getHours()).padStart(2, "0");
    const mins = String(d.getMinutes()).padStart(2, "0");
    return `${month}/${day} ${hours}:${mins}`;
  }

  function getSelectedDayObject() {
    if (!state.payload || !Array.isArray(state.payload.days)) return null;
    return (
      state.payload.days.find((d) => d.date === state.selectedDate) ||
      state.payload.days[0] ||
      null
    );
  }

  function getVisibleSchedules(dayObj) {
    if (!dayObj || !Array.isArray(dayObj.schedules)) return [];
    const counts = new Map();
    const keyed = dayObj.schedules.map((item) => {
      const idx = counts.get(item.name) || 0;
      counts.set(item.name, idx + 1);
      return { ...item, selectionKey: `${item.name}#${idx}` };
    });
    if (!state.onlyScheduled) return keyed;
    return keyed.filter((item) => item.has_schedule);
  }

  function updateFilterButton() {
    els.filterToggle.setAttribute("aria-pressed", String(state.onlyScheduled));
  }

  function renderMetaStatus(isError = false) {
    if (isError) {
      els.metaStatus.textContent = navigator.onLine
        ? "データ未取得"
        : "オフライン（キャッシュなし）";
      return;
    }
    if (!state.payload) {
      els.metaStatus.textContent = "読込中...";
      return;
    }
    const updated = formatGeneratedAt(state.payload.generated_at);
    const offlineTag = navigator.onLine ? "" : " ・オフライン";
    els.metaStatus.textContent = `更新: ${updated}${offlineTag}`;
  }

  function renderDateBar() {
    els.dateList.replaceChildren();
    if (!state.payload || !Array.isArray(state.payload.days)) return;

    let activeButton = null;

    state.payload.days.forEach((dayObj) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.role = "tab";
      btn.className = "date-btn";

      if (dayObj.weekday === "土") btn.classList.add("is-sat");
      if (dayObj.weekday === "日") btn.classList.add("is-sun");
      if (dayObj.is_base_date) btn.classList.add("is-base");
      if (dayObj.date === state.selectedDate) {
        btn.classList.add("is-active");
        btn.setAttribute("aria-selected", "true");
        activeButton = btn;
      } else {
        btn.setAttribute("aria-selected", "false");
      }

      const numSpan = document.createElement("span");
      numSpan.className = "date-num";
      numSpan.textContent = dayObj.label || dayObj.date;

      const wdSpan = document.createElement("span");
      wdSpan.className = "date-weekday";
      wdSpan.textContent = `(${dayObj.weekday || ""})`;

      btn.append(numSpan, wdSpan);
      btn.addEventListener("click", () => {
        state.selectedDate = dayObj.date;
        renderAll();
      });

      els.dateList.appendChild(btn);
    });

    if (activeButton) {
      activeButton.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
        inline: "center"
      });
    }
  }

  function renderNameList(dayObj) {
    els.nameList.replaceChildren();

    if (!dayObj) {
      els.personCount.textContent = "0";
      return;
    }

    if (dayObj.sheet_found === false) {
      els.personCount.textContent = "0";
      const msg = document.createElement("div");
      msg.className = "empty-state";
      msg.textContent = "対象月のシートがありません";
      els.nameList.appendChild(msg);
      return;
    }

    const schedules = getVisibleSchedules(dayObj);
    els.personCount.textContent = String(schedules.length);

    if (schedules.length === 0) {
      const msg = document.createElement("div");
      msg.className = "empty-state";
      msg.textContent = state.onlyScheduled
        ? "この日に予定がある人はいません"
        : "名前データがありません";
      els.nameList.appendChild(msg);
      return;
    }

    // 選択中の人物が現在のリストに存在しない場合は先頭を選択
    if (!schedules.some((item) => item.selectionKey === state.selectedKey)) {
      state.selectedKey = schedules[0].selectionKey;
    }

    schedules.forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.role = "option";
      btn.className = "name-btn";
      btn.classList.add(item.has_schedule ? "has-schedule" : "no-schedule");

      const isActive = item.selectionKey === state.selectedKey;
      if (isActive) {
        btn.classList.add("is-active");
      }
      btn.setAttribute("aria-selected", String(isActive));

      const label = document.createElement("span");
      label.className = "name-label";
      label.textContent = item.name;

      const dot = document.createElement("span");
      dot.className = "name-dot";
      dot.setAttribute("aria-hidden", "true");

      btn.append(label, dot);
      btn.addEventListener("click", () => {
        state.selectedKey = item.selectionKey;
        localStorage.setItem(STORAGE_SELECTED_KEY, item.selectionKey);
        renderNameList(dayObj);
        renderDetailPane(dayObj);
      });

      els.nameList.appendChild(btn);
    });
  }

  function createFieldCard(labelText, valueText, options = {}) {
    const card = document.createElement("div");
    card.className = "field-card";

    const label = document.createElement("div");
    label.className = "field-label";
    label.textContent = labelText;

    card.appendChild(label);

    if (options.isVehicle && valueText) {
      const badge = document.createElement("span");
      badge.className = "vehicle-badge";
      badge.textContent = valueText;
      card.appendChild(badge);
    } else {
      const value = document.createElement("div");
      value.className = "field-value";
      if (options.isTitle) value.classList.add("is-title");
      if (!valueText) {
        value.classList.add("is-empty");
        value.textContent = "（未入力）";
      } else {
        value.textContent = valueText;
      }
      card.appendChild(value);
    }

    return card;
  }

  function renderDetailPane(dayObj) {
    els.detailContent.replaceChildren();

    if (!dayObj) {
      const msg = document.createElement("div");
      msg.className = "empty-state";
      msg.textContent = "表示できる予定データがありません。";
      els.detailContent.appendChild(msg);
      return;
    }

    if (dayObj.sheet_found === false) {
      const msg = document.createElement("div");
      msg.className = "empty-state";
      msg.textContent = `${dayObj.label} (${dayObj.weekday}) の対象月シートが見つかりませんでした。`;
      els.detailContent.appendChild(msg);
      return;
    }

    const schedules = getVisibleSchedules(dayObj);
    const entry = schedules.find((item) => item.selectionKey === state.selectedKey);

    if (!entry) {
      const msg = document.createElement("div");
      msg.className = "empty-state";
      msg.textContent = "左の一覧から名前を選択してください。";
      els.detailContent.appendChild(msg);
      return;
    }

    const header = document.createElement("div");
    header.className = "detail-header";

    const personTitle = document.createElement("h2");
    personTitle.className = "detail-person-name";
    personTitle.textContent = entry.name;

    const dateLabel = document.createElement("span");
    dateLabel.className = "detail-date-label";
    dateLabel.textContent = `${dayObj.label} (${dayObj.weekday})`;

    header.append(personTitle, dateLabel);
    els.detailContent.appendChild(header);

    if (!entry.has_schedule) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "この日の予定はありません。";
      els.detailContent.appendChild(empty);
      return;
    }

    els.detailContent.append(
      createFieldCard("タイトル", entry.title, { isTitle: true }),
      createFieldCard("詳細", entry.detail),
      createFieldCard("車番", entry.vehicle, { isVehicle: true })
    );
  }

  function renderAll() {
    updateFilterButton();
    renderMetaStatus(false);
    renderDateBar();
    const dayObj = getSelectedDayObject();
    if (dayObj && dayObj.date !== state.selectedDate) {
      state.selectedDate = dayObj.date;
    }
    renderNameList(dayObj);
    renderDetailPane(dayObj);
  }

  function renderLoadError(message) {
    renderMetaStatus(true);
    els.dateList.replaceChildren();
    els.nameList.replaceChildren();
    els.personCount.textContent = "0";
    els.detailContent.replaceChildren();

    const box = document.createElement("div");
    box.className = "notice-box";
    box.textContent = message;
    els.detailContent.appendChild(box);
  }

  async function loadSchedule(forceNetwork = false) {
    try {
      const fetchOptions = forceNetwork ? { cache: "no-store" } : {};
      const response = await fetch(DATA_URL, fetchOptions);
      if (!response.ok) {
        if (response.status === 404) {
          throw new Error(
            "スケジュールデータ（data/schedule.json）がまだ作成されていません。Windows側で extract_schedule.py を実行して GitHub へ push してください。"
          );
        }
        throw new Error(`データ取得エラー (HTTP ${response.status})`);
      }

      const payload = await response.json();
      if (!payload || !Array.isArray(payload.days) || payload.days.length === 0) {
        throw new Error("スケジュールデータの形式が不正、または日付データが空です。");
      }

      state.payload = payload;
      const baseDay = payload.days.find((d) => d.is_base_date) || payload.days[0];
      if (!state.selectedDate || !payload.days.some((d) => d.date === state.selectedDate)) {
        state.selectedDate = baseDay.date;
      }
      renderAll();
    } catch (err) {
      renderLoadError(err instanceof Error ? err.message : "データの読み込みに失敗しました。");
    }
  }

  function registerServiceWorker() {
    if ("serviceWorker" in navigator) {
      window.addEventListener("load", () => {
        navigator.serviceWorker.register("./sw.js").catch(() => {
          // Service Worker 登録失敗時もアプリ本体は動作を継続
        });
      });
    }
  }

  els.filterToggle.addEventListener("click", () => {
    state.onlyScheduled = !state.onlyScheduled;
    localStorage.setItem(STORAGE_FILTER_ONLY_KEY, String(state.onlyScheduled));
    renderAll();
  });

  els.refreshBtn.addEventListener("click", () => {
    loadSchedule(true);
  });

  window.addEventListener("online", () => renderMetaStatus(false));
  window.addEventListener("offline", () => renderMetaStatus(false));

  registerServiceWorker();
  loadSchedule(false);
})();
