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
    const resizerLeft = document.getElementById("resizer-left");
    const totalWidth = layout ? layout.getBoundingClientRect().width : window.innerWidth;
    
    // En embed, no existe left-sidebar → leftPx = 0, solo contamos 1 resizer (derecho)
    const hasLeftSidebar = resizerLeft !== null;
    const leftPx = hasLeftSidebar ? getCurrentWidthPx("--left-col-width", DEFAULT_LEFT_PX) : 0;
    const resizersCount = hasLeftSidebar ? 2 : 1;
    
    const maxRight = Math.max(MIN_RIGHT_PX, totalWidth - MIN_CENTER_PX - leftPx - RESIZER_PX * resizersCount);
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
    
    // Solo aplicar lógica del panel izquierdo si existe (en workspace standalone, no en embed)
    if (resizerLeft) {
      applyLeftWidth(savedLeft);
    }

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

    if (resizerLeft) {
      bindHorizontalResizer(resizerLeft, "left");
    }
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

  /**
   * Scroll robusto asíncrono para garantizar que el spinner sea visible.
   * Se llama tras inyectar la burbuja del usuario.
   * Usa requestAnimationFrame para permitir el repintado antes de hacer scroll.
   */
  function scrollChatToBottomRobust() {
    const messages = document.getElementById("chat-messages");
    const spinner = document.getElementById("swarm-spinner");
    
    if (!messages) return;

    // Permitir que el navegador repinte tras inyectar burbuja + cambios de altura
    requestAnimationFrame(() => {
      // Scroll estándar primero
      messages.scrollTop = messages.scrollHeight;
      
      // Luego, si existe el spinner, hacer scroll a él específicamente
      // (garantiza que siempre sea visible, incluso si es pequeño)
      if (spinner) {
        spinner.scrollIntoView({ behavior: "smooth", block: "end" });
      }
    });
  }

  /**
   * Inyecta optimistically la burbuja del usuario en el chat.
   * Se llama al hacer submit del formulario antes de que HTMX lo procese.
   * El servidor devolverá el panel con la burbuja real, así que no habrá duplicados.
   */
  function injectOptimisticUserMessage() {
    const textarea = document.getElementById("chat-message-input");
    const fileInput = document.getElementById("chat-file-input");
    const messages = document.getElementById("chat-messages");

    if (!textarea || !messages) return;

    const message = textarea.value.trim();
    const files = Array.from(fileInput?.files || []);

    if (!message && files.length === 0) {
      // No hay nada que enviar, no inyectar
      return;
    }

    // Crear burbuja del usuario (justificada a la derecha, estilo oscuro)
    const userBubble = document.createElement("div");
    userBubble.className = "flex justify-end";

    const bubbleContent = document.createElement("div");
    bubbleContent.className =
      "max-w-2xl rounded-2xl px-4 py-3 text-sm shadow-sm border bg-slate-900 text-white border-slate-900";

    // Contenido del mensaje (con saltos de línea preservados)
    const messageDiv = document.createElement("div");
    messageDiv.className = "whitespace-pre-line leading-relaxed text-[13px]";
    messageDiv.textContent = message || "(Adjunto documentación)";
    bubbleContent.appendChild(messageDiv);

    // Si hay archivos adjuntos, mostrar los nombres
    if (files.length > 0) {
      const attachmentsDiv = document.createElement("div");
      attachmentsDiv.className = "mt-2 flex flex-wrap gap-1.5";

      files.forEach((file) => {
        const chip = document.createElement("span");
        chip.className = "text-[11px] px-2 py-0.5 rounded bg-white/15 border border-white/20";
        chip.textContent = file.name;
        attachmentsDiv.appendChild(chip);
      });

      bubbleContent.appendChild(attachmentsDiv);
    }

    userBubble.appendChild(bubbleContent);

    // Inyectar la burbuja ANTES del #swarm-spinner
    const spinner = document.getElementById("swarm-spinner");
    if (spinner) {
      spinner.parentNode?.insertBefore(userBubble, spinner);
    } else {
      messages.appendChild(userBubble);
    }

    // Limpiar textarea y resetear altura
    textarea.value = "";
    autoResizeTextarea(textarea);

    // Limpiar preview de archivos
    if (fileInput) {
      fileInput.value = "";
      renderSelectedFiles(fileInput);
    }

    // Scroll robusto al final (garantiza visibilidad del spinner)
    scrollChatToBottomRobust();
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

    // Control de estado procesando con HTMX + optimistic UI: inyectar burbuja del usuario inmediatamente
    document.addEventListener("htmx:configRequest", (event) => {
      const elt = event.detail.elt;
      if (elt && (elt.id === "chat-form" || elt.closest("#chat-form"))) {
        // 1. Inyectar optimistically la burbuja del usuario (vacia textarea, limpia files, scrollea)
        injectOptimisticUserMessage();

        // 2. Deshabilitar botón Enviar durante procesamiento
        const form = elt.id === "chat-form" ? elt : elt.closest("#chat-form");
        const submitBtn = form.querySelector("#chat-submit-btn, button[type='submit']");
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.setAttribute("aria-disabled", "true");
        }
         
         // 3. REFUERZO (Opción A): Forzar visibilidad del spinner manualmente
         //    (por si la clase CSS no se activa por cambios en el árbol DOM)
         const spinner = document.getElementById("swarm-spinner");
         if (spinner) {
           spinner.style.display = "flex";
         }
         
         // 4. Scroll ROBUSTO para garantizar que el indicador de procesamiento sea visible
        scrollChatToBottomRobust();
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
         
         // REFUERZO (Opción A): Ocultar spinner en caso de error
         //    (aunque el swap del panel lo reemplazará, esto cubre errores de red)
         const spinner = document.getElementById("swarm-spinner");
         if (spinner) {
           spinner.style.display = "none";
         }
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
    
    // Interceptar formulario de perfil de usuario para añadir user_id del query param
    document.addEventListener("htmx:configRequest", (event) => {
      if (event.detail.target && event.detail.target.id === "user-profile-form") {
        // Extraer user_id del query param actual
        const urlParams = new URLSearchParams(window.location.search);
        const userId = urlParams.get("user_id") || "default";
        event.detail.formData.set("user_id", userId);
      }
    });
  });
})();
