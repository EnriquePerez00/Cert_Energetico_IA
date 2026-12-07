/* Interacciones UX: 3 columnas redimensionables, toggle de panel derecho y compositor de chat */
(() => {
  const LEFT_WIDTH_KEY = "cee_left_col_px";
  const RIGHT_WIDTH_KEY = "cee_right_col_px";
  const RIGHT_OPEN_KEY = "cee_right_panel_open";

  const DEFAULT_LEFT_PX = 300;
  const DEFAULT_RIGHT_PX = 400;
  const MIN_LEFT_PX = 220;
  const MIN_CENTER_PX = 320;
  const MIN_RIGHT_PX = 280;
  const RESIZER_PX = 8;

  const rootStyle = document.documentElement.style;

  function readNumber(key, fallback) {
    try {
      const parsed = parseFloat(window.localStorage.getItem(key) || "");
      return Number.isFinite(parsed) ? parsed : fallback;
    } catch {
      return fallback;
    }
  }

  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, String(value));
    } catch {
      // Ignorar si localStorage no está disponible
    }
  }

  function isRightPanelOpen() {
    const rightSidebar = document.getElementById("right-sidebar");
    return Boolean(rightSidebar && !rightSidebar.classList.contains("is-collapsed"));
  }

  function getCurrentWidthPx(varName, fallback) {
    const raw = getComputedStyle(document.documentElement).getPropertyValue(varName);
    const parsed = parseFloat(raw);
    return Number.isFinite(parsed) ? parsed : fallback;
  }

  function applyLeftWidth(px) {
    const layout = document.getElementById("workspace-layout");
    const resizerLeft = document.getElementById("resizer-left");
    const totalWidth = layout ? layout.getBoundingClientRect().width : window.innerWidth;
    const rightOpen = isRightPanelOpen();
    const rightPx = rightOpen ? getCurrentWidthPx("--right-col-width", DEFAULT_RIGHT_PX) : 0;
    const resizersTotal = rightOpen ? RESIZER_PX * 2 : RESIZER_PX;
    const maxLeft = Math.max(MIN_LEFT_PX, totalWidth - MIN_CENTER_PX - rightPx - resizersTotal);
    const clamped = Math.round(Math.max(MIN_LEFT_PX, Math.min(maxLeft, px)));

    rootStyle.setProperty("--left-col-width", `${clamped}px`);
    if (resizerLeft) {
      resizerLeft.setAttribute("aria-valuenow", String(clamped));
      resizerLeft.setAttribute("aria-valuemax", String(Math.round(maxLeft)));
    }
    writeStorage(LEFT_WIDTH_KEY, clamped);
  }

  function applyRightWidth(px) {
    const layout = document.getElementById("workspace-layout");
    const resizerRight = document.getElementById("resizer-right");
    const totalWidth = layout ? layout.getBoundingClientRect().width : window.innerWidth;
    const leftPx = getCurrentWidthPx("--left-col-width", DEFAULT_LEFT_PX);
    const maxRight = Math.max(MIN_RIGHT_PX, totalWidth - MIN_CENTER_PX - leftPx - RESIZER_PX * 2);
    const clamped = Math.round(Math.max(MIN_RIGHT_PX, Math.min(maxRight, px)));

    rootStyle.setProperty("--right-col-width", `${clamped}px`);
    if (resizerRight) {
      resizerRight.setAttribute("aria-valuenow", String(clamped));
      resizerRight.setAttribute("aria-valuemax", String(Math.round(maxRight)));
    }
    writeStorage(RIGHT_WIDTH_KEY, clamped);
  }

  function setRightPanelOpen(open, persist = true) {
    const rightSidebar = document.getElementById("right-sidebar");
    const resizerRight = document.getElementById("resizer-right");
    const toggleBtn = document.getElementById("toggle-right-panel-btn");
    if (!rightSidebar || !toggleBtn) return;

    rightSidebar.classList.toggle("is-collapsed", !open);
    if (resizerRight) {
      resizerRight.classList.toggle("is-collapsed", !open);
    }
    toggleBtn.setAttribute("aria-expanded", open ? "true" : "false");

    if (persist) {
      writeStorage(RIGHT_OPEN_KEY, open ? "true" : "false");
    }

    if (open) {
      applyRightWidth(readNumber(RIGHT_WIDTH_KEY, DEFAULT_RIGHT_PX));
    }
  }

  function initWorkspaceLayout() {
    const layout = document.getElementById("workspace-layout");
    const resizerLeft = document.getElementById("resizer-left");
    const resizerRight = document.getElementById("resizer-right");
    const toggleBtn = document.getElementById("toggle-right-panel-btn");
    if (!layout) return;

    // Restaurar anchos guardados
    const savedLeft = readNumber(LEFT_WIDTH_KEY, DEFAULT_LEFT_PX);
    const savedRight = readNumber(RIGHT_WIDTH_KEY, DEFAULT_RIGHT_PX);
    rootStyle.setProperty("--left-col-width", `${savedLeft}px`);
    rootStyle.setProperty("--right-col-width", `${savedRight}px`);

    // Restaurar visibilidad de la 3ª columna (por defecto abierta si no hay preferencia guardada)
    let initialOpen = true;
    try {
      const savedOpen = window.localStorage.getItem(RIGHT_OPEN_KEY);
      if (savedOpen === "false") {
        initialOpen = false;
      }
    } catch {
      initialOpen = true;
    }
    setRightPanelOpen(initialOpen, false);
    applyLeftWidth(savedLeft);

    // Delegación robusta al hacer click en el botón o cualquier elemento interno (SVG/path/rect)
    document.addEventListener("click", (event) => {
      const btn = event.target.closest("#toggle-right-panel-btn");
      if (btn) {
        event.preventDefault();
        setRightPanelOpen(!isRightPanelOpen(), true);
      }
    });

    const bindHorizontalResizer = (resizer, mode) => {
      if (!resizer) return;
      let dragging = false;

      const updateFromClientX = (clientX) => {
        const rect = layout.getBoundingClientRect();
        if (rect.width <= 0) return;
        if (mode === "left") {
          applyLeftWidth(clientX - rect.left);
        } else {
          applyRightWidth(rect.right - clientX);
        }
      };

      resizer.addEventListener("pointerdown", (event) => {
        if (event.button !== 0 && event.pointerType === "mouse") return;
        dragging = true;
        resizer.classList.add("is-active");
        document.body.classList.add("is-resizing-horizontal");
        if (resizer.setPointerCapture) {
          resizer.setPointerCapture(event.pointerId);
        }
        event.preventDefault();
      });

      resizer.addEventListener("pointermove", (event) => {
        if (!dragging) return;
        updateFromClientX(event.clientX);
      });

      const stopDrag = (event) => {
        if (!dragging) return;
        dragging = false;
        resizer.classList.remove("is-active");
        document.body.classList.remove("is-resizing-horizontal");
        if (resizer.releasePointerCapture && event.pointerId !== undefined) {
          try {
            resizer.releasePointerCapture(event.pointerId);
          } catch {
            // Ya liberado
          }
        }
      };

      resizer.addEventListener("pointerup", stopDrag);
      resizer.addEventListener("pointercancel", stopDrag);

      resizer.addEventListener("keydown", (event) => {
        const step = 20;
        if (mode === "left") {
          const current = getCurrentWidthPx("--left-col-width", DEFAULT_LEFT_PX);
          if (event.key === "ArrowLeft") {
            event.preventDefault();
            applyLeftWidth(current - step);
          } else if (event.key === "ArrowRight") {
            event.preventDefault();
            applyLeftWidth(current + step);
          } else if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            applyLeftWidth(DEFAULT_LEFT_PX);
          }
        } else {
          const current = getCurrentWidthPx("--right-col-width", DEFAULT_RIGHT_PX);
          if (event.key === "ArrowLeft") {
            event.preventDefault();
            applyRightWidth(current + step);
          } else if (event.key === "ArrowRight") {
            event.preventDefault();
            applyRightWidth(current - step);
          } else if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            applyRightWidth(DEFAULT_RIGHT_PX);
          }
        }
      });

      resizer.addEventListener("dblclick", () => {
        if (mode === "left") {
          applyLeftWidth(DEFAULT_LEFT_PX);
        } else {
          applyRightWidth(DEFAULT_RIGHT_PX);
        }
      });
    };

    bindHorizontalResizer(resizerLeft, "left");
    bindHorizontalResizer(resizerRight, "right");

    // Recalcular límites si cambia el tamaño de la ventana
    window.addEventListener("resize", () => {
      if (window.innerWidth >= 1024) {
        applyLeftWidth(getCurrentWidthPx("--left-col-width", DEFAULT_LEFT_PX));
        if (isRightPanelOpen()) {
          applyRightWidth(getCurrentWidthPx("--right-col-width", DEFAULT_RIGHT_PX));
        }
      }
    });
  }

  function autoResizeTextarea(textarea) {
    if (!textarea) return;
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 160)}px`;
  }

  function renderSelectedFiles(fileInput) {
    const preview = document.getElementById("chat-file-preview");
    if (!preview || !fileInput) return;
    preview.innerHTML = "";
    const files = Array.from(fileInput.files || []);
    if (files.length === 0) return;

    files.forEach((file) => {
      const chip = document.createElement("span");
      chip.className =
        "inline-flex items-center gap-1 max-w-[180px] truncate text-[11px] font-medium px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-800 border border-emerald-200";
      chip.title = file.name;
      chip.textContent = file.name;
      preview.appendChild(chip);
    });

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className =
      "text-[11px] text-slate-400 hover:text-slate-700 px-1 rounded transition";
    clearBtn.setAttribute("aria-label", "Quitar archivos adjuntos");
    clearBtn.title = "Quitar archivos";
    clearBtn.textContent = "×";
    clearBtn.addEventListener("click", () => {
      fileInput.value = "";
      renderSelectedFiles(fileInput);
    });
    preview.appendChild(clearBtn);
  }

  function scrollChatToBottom() {
    const messages = document.getElementById("chat-messages");
    if (messages) {
      messages.scrollTop = messages.scrollHeight;
    }
  }

  function initChatDelegation() {
    // Auto-resize textarea al escribir
    document.addEventListener("input", (event) => {
      const target = event.target;
      if (target && target.id === "chat-message-input") {
        autoResizeTextarea(target);
      }
    });

    // IME-safe Enter para enviar (Shift+Enter para salto de línea)
    document.addEventListener("keydown", (event) => {
      const target = event.target;
      if (!target || target.id !== "chat-message-input") return;
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        if (event.isComposing || event.keyCode === 229) {
          return;
        }
        const form = target.closest("form");
        if (form) {
          const submitBtn = form.querySelector("#chat-submit-btn, button[type='submit']");
          if (submitBtn && (submitBtn.disabled || form.classList.contains("htmx-request"))) {
            return;
          }
          form.requestSubmit();
        }
      }
    });

    // Control de estado procesando con HTMX: deshabilitar botón Enviar manteniendo textarea interactivo
    document.addEventListener("htmx:configRequest", (event) => {
      const elt = event.detail.elt;
      if (elt && (elt.id === "chat-form" || elt.closest("#chat-form"))) {
        const form = elt.id === "chat-form" ? elt : elt.closest("#chat-form");
        const submitBtn = form.querySelector("#chat-submit-btn, button[type='submit']");
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.setAttribute("aria-disabled", "true");
        }
        // Scroll para mostrar el indicador de procesamiento (3 puntos) inmediatamente
        scrollChatToBottom();
      }
    });

    const resetSubmitBtn = (event) => {
      const elt = event.detail.elt;
      if (elt && (elt.id === "chat-form" || elt.closest("#chat-form"))) {
        const form = elt.id === "chat-form" ? elt : elt.closest("#chat-form");
        const submitBtn = form ? form.querySelector("#chat-submit-btn, button[type='submit']") : null;
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.removeAttribute("aria-disabled");
        }
      }
    };

    document.addEventListener("htmx:afterRequest", resetSubmitBtn);
    document.addEventListener("htmx:sendError", resetSubmitBtn);
    document.addEventListener("htmx:responseError", resetSubmitBtn);

    // Previsualización de archivos seleccionados desde el icono clip
    document.addEventListener("change", (event) => {
      const target = event.target;
      if (target && target.id === "chat-file-input") {
        renderSelectedFiles(target);
      }
    });

    // Mantener scroll al final tras recargas HTMX del panel de chat
    document.addEventListener("htmx:afterSwap", (event) => {
      if (event.target && event.target.id === "chat-panel") {
        scrollChatToBottom();
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initWorkspaceLayout();
    initChatDelegation();
    scrollChatToBottom();
  });
})();
