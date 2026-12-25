export type MicrophoneAction = "status" | "toggle";

export interface MeetingMicrophoneResult {
  found: boolean;
  enabled?: boolean;
  clicked: boolean;
  /** Кнопка нажата, но сервис не сменил подпись за отведённое время. */
  unconfirmed?: boolean;
  /** Подпись найденной кнопки и число кандидатов — для диагностики. */
  label?: string;
  candidates?: number;
}

/**
 * Выполняется через chrome.scripting в выбранной вкладке.
 * Функция намеренно самодостаточна: браузер сериализует её без импортов и замыканий.
 */
export async function meetingMicrophone(
  action: MicrophoneAction,
  confirmTimeoutMs = 1500,
): Promise<MeetingMicrophoneResult> {
  interface Candidate {
    element: HTMLElement;
    label: string;
    score: number;
  }

  const labelOf = (element: HTMLElement): string => [
    element.getAttribute("aria-label"),
    element.getAttribute("data-tooltip"),
    element.getAttribute("title"),
    element.textContent,
  ].filter(Boolean).join(" ").replace(/\s+/g, " ").trim();

  const stateOf = (element: HTMLElement, label: string): boolean | undefined => {
    const normalized = label.toLocaleLowerCase();
    const muted = element.getAttribute("data-is-muted");
    if (muted === "true") return false;
    if (muted === "false") return true;
    if (/turn on|unmute|enable (the )?mic|включить микр/.test(normalized)) return false;
    if (/turn off|mute|disable (the )?mic|выключить микр|отключить микр/.test(normalized)) return true;
    if (/микрофон выключен|микрофон отключен|microphone (is )?off|mic (is )?off/.test(normalized)) return false;
    if (/микрофон включен|microphone (is )?on|mic (is )?on/.test(normalized)) return true;
    const pressed = element.getAttribute("aria-pressed");
    if (pressed === "true") return true;
    if (pressed === "false") return false;
    return undefined;
  };

  const isVisible = (element: HTMLElement): boolean => {
    if (element.isConnected === false) return false;
    if (typeof element.checkVisibility === "function" && !element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) {
      return false;
    }
    if (typeof element.getBoundingClientRect === "function") {
      const rect = element.getBoundingClientRect();
      if (rect.width < 4 || rect.height < 4) return false;
    }
    return true;
  };

  // Сервисы держат в DOM скрытые копии кнопок (узкая панель, меню «ещё»):
  // кликать нужно только по видимой. disabled учитываем лишь при выборе цели —
  // во время переключения кнопка может временно блокироваться.
  const findCandidates = (forClick: boolean): Candidate[] => Array.from(
    document.querySelectorAll<HTMLElement>("button, [role='button']"),
  ).map((element): Candidate | undefined => {
    if (element.getAttribute("aria-hidden") === "true") return undefined;
    if (forClick && element.hasAttribute("disabled")) return undefined;
    if (!isVisible(element)) return undefined;
    const label = labelOf(element);
    const normalized = label.toLocaleLowerCase();
    if (!/microphone|(?:^|\s)mic(?:\s|$)|микрофон|(?:^|\s)микро(?:\s|$)/.test(normalized)) return undefined;
    if (/settings|setting|devices|настрой|устройств|выбрать|select/.test(normalized)) return undefined;
    const state = stateOf(element, label);
    const score = state !== undefined ? 0 : /^(microphone|mic|микрофон|микро)$/i.test(label) ? 1 : 2;
    return { element, label, score };
  }).filter((candidate): candidate is Candidate => candidate !== undefined)
    .sort((left, right) => left.score - right.score);

  const candidates = findCandidates(true);
  const target = candidates[0];
  if (!target) return { found: false, clicked: false, candidates: 0 };
  const before = stateOf(target.element, target.label);
  if (action === "status") {
    return { found: true, enabled: before, clicked: false, label: target.label, candidates: candidates.length };
  }

  // Повторяем последовательность событий настоящего клика: часть интерфейсов
  // слушает pointerdown/mouseup, а не только click.
  const element = target.element;
  if (typeof element.dispatchEvent === "function" && typeof element.getBoundingClientRect === "function") {
    const rect = element.getBoundingClientRect();
    const point = { bubbles: true, cancelable: true, composed: true, clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2, button: 0 };
    const PointerCtor = typeof PointerEvent === "function" ? PointerEvent : MouseEvent;
    element.dispatchEvent(new PointerCtor("pointerdown", { ...point, pointerType: "mouse", isPrimary: true } as PointerEventInit));
    element.dispatchEvent(new MouseEvent("mousedown", { ...point, buttons: 1 }));
    element.dispatchEvent(new PointerCtor("pointerup", { ...point, pointerType: "mouse", isPrimary: true } as PointerEventInit));
    element.dispatchEvent(new MouseEvent("mouseup", point));
  }
  element.click();

  // Подпись меняется асинхронно, а кнопка может быть перерисована заново:
  // читаем ту же кнопку, если она жива, иначе лучшую видимую.
  const current = (): { enabled?: boolean; label?: string } => {
    const all = findCandidates(false);
    const updated = all.find((candidate) => candidate.element === element) ?? all[0];
    if (!updated) return {};
    const label = labelOf(updated.element);
    return { enabled: stateOf(updated.element, label), label };
  };
  const deadline = Date.now() + confirmTimeoutMs;
  let after = current();
  if (before === undefined) {
    await new Promise((resolve) => setTimeout(resolve, Math.min(500, confirmTimeoutMs)));
    after = current();
  }
  while (before !== undefined && after.enabled === before && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 60));
    after = current();
  }
  return {
    found: true,
    enabled: after.enabled,
    clicked: true,
    unconfirmed: before !== undefined && after.enabled === before,
    label: after.label ?? target.label,
    candidates: candidates.length,
  };
}
