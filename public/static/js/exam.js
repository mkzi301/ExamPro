(function () {
    const cfg = window.EXAM_CONFIG;
    if (!cfg || !cfg.questions.length) return;

    const questions = cfg.questions;
    let currentIndex = 0;
    let remainingSeconds = cfg.remainingSeconds;
    let isSubmitting = false;

    const timerEl = document.getElementById("timerDisplay");
    const saveStatusEl = document.getElementById("saveStatus");
    const qHeaderEl = document.getElementById("questionHeader");
    const qMarksEl = document.getElementById("questionMarks");
    const qTextEl = document.getElementById("questionText");
    const optionsEl = document.getElementById("optionsContainer");
    const gridEl = document.getElementById("questionGrid");
    const markBtn = document.getElementById("markReviewBtn");
    const prevBtn = document.getElementById("prevBtn");
    const clearBtn = document.getElementById("clearBtn");
    const saveNextBtn = document.getElementById("saveNextBtn");
    const submitForm = document.getElementById("submitExamForm");
    const timedOutInput = document.getElementById("timedOutInput");
    const submitModal = new bootstrap.Modal(document.getElementById("submitModal"));

    function formatTime(sec) {
        const s = Math.max(0, sec);
        const hrs = Math.floor(s / 3600);
        const mins = Math.floor((s % 3600) / 60);
        const secs = s % 60;
        const pad = (n) => String(n).padStart(2, "0");
        return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
    }

    function updateTimer() {
        timerEl.textContent = formatTime(remainingSeconds);
        if (remainingSeconds <= 60) {
            timerEl.classList.add("text-danger");
        }
        if (remainingSeconds <= 0 && !isSubmitting) {
            isSubmitting = true;
            timedOutInput.value = "1";
            submitForm.submit();
            return;
        }
        remainingSeconds -= 1;
    }

    async function saveQuestionState(q) {
        saveStatusEl.textContent = "Saving...";
        try {
            const resp = await fetch(cfg.autosaveUrl, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": cfg.csrfToken
                },
                body: JSON.stringify({
                    test_question_id: q.id,
                    selected_option: q.selected_option,
                    marked_for_review: q.marked_for_review
                })
            });
            const data = await resp.json();
            if (data.expired && data.redirect_url) {
                window.location.href = data.redirect_url;
                return;
            }
            if (resp.ok && typeof data.remaining_seconds === "number") {
                remainingSeconds = data.remaining_seconds;
                saveStatusEl.textContent = "Saved";
            } else {
                saveStatusEl.textContent = "Save pending (retrying on next action)";
            }
        } catch (_err) {
            saveStatusEl.textContent = "Connection issue — will retry";
        }
    }

    function renderGrid() {
        gridEl.innerHTML = "";
        questions.forEach((q, idx) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.textContent = q.number;
            btn.className = "btn btn-sm border ";
            if (q.marked_for_review) {
                btn.className += "q-btn-review";
            } else if (q.selected_option) {
                btn.className += "q-btn-answered";
            } else {
                btn.className += "q-btn-unanswered";
            }
            if (idx === currentIndex) {
                btn.className += " q-btn-current";
            }
            btn.addEventListener("click", () => {
                saveQuestionState(questions[currentIndex]);
                currentIndex = idx;
                renderQuestion();
            });
            gridEl.appendChild(btn);
        });
    }

    function renderQuestion() {
        const q = questions[currentIndex];
        qHeaderEl.textContent = `Question ${q.number} of ${questions.length}`;
        qMarksEl.textContent = `${q.marks} Mark(s)`;
        qTextEl.textContent = q.text;
        markBtn.textContent = q.marked_for_review ? "Unmark Review" : "Mark for Review";
        prevBtn.disabled = currentIndex === 0;
        saveNextBtn.textContent = currentIndex === questions.length - 1 ? "Save" : "Save & Next";

        optionsEl.innerHTML = "";
        const labels = ["A", "B", "C", "D"];
        q.options.forEach((opt, i) => {
            const wrapper = document.createElement("label");
            wrapper.className = "option-card d-flex align-items-center gap-2";
            const radio = document.createElement("input");
            radio.type = "radio";
            radio.name = "mcq_option";
            radio.value = opt.key;
            radio.checked = q.selected_option === opt.key;
            radio.addEventListener("change", () => {
                q.selected_option = opt.key;
                renderGrid();
                saveQuestionState(q);
            });
            const span = document.createElement("span");
            span.textContent = `${labels[i]}. ${opt.text}`;
            wrapper.appendChild(radio);
            wrapper.appendChild(span);
            optionsEl.appendChild(wrapper);
        });

        renderGrid();
    }

    prevBtn.addEventListener("click", () => {
        if (currentIndex > 0) {
            saveQuestionState(questions[currentIndex]);
            currentIndex -= 1;
            renderQuestion();
        }
    });

    saveNextBtn.addEventListener("click", async () => {
        await saveQuestionState(questions[currentIndex]);
        if (currentIndex < questions.length - 1) {
            currentIndex += 1;
            renderQuestion();
        }
    });

    markBtn.addEventListener("click", () => {
        const q = questions[currentIndex];
        q.marked_for_review = !q.marked_for_review;
        renderQuestion();
        saveQuestionState(q);
    });

    clearBtn.addEventListener("click", () => {
        const q = questions[currentIndex];
        q.selected_option = null;
        renderQuestion();
        saveQuestionState(q);
    });

    document.getElementById("openSubmitModalBtn").addEventListener("click", () => {
        const answered = questions.filter((q) => q.selected_option !== null).length;
        const review = questions.filter((q) => q.marked_for_review).length;
        document.getElementById("submitSummaryText").textContent =
            `Answered: ${answered} of ${questions.length} | Marked for Review: ${review}`;
        submitModal.show();
    });

    document.getElementById("confirmSubmitBtn").addEventListener("click", () => {
        isSubmitting = true;
        submitForm.submit();
    });

    document.addEventListener("visibilitychange", () => {
        if (document.hidden && !isSubmitting) {
            fetch(cfg.tabSwitchUrl, {
                method: "POST",
                headers: { "X-CSRFToken": cfg.csrfToken }
            })
                .then((r) => r.json())
                .then((d) => {
                    if (typeof d.tab_switch_count === "number") {
                        document.getElementById("tabSwitchCount").textContent = d.tab_switch_count;
                        document.getElementById("tabWarningBanner").classList.remove("d-none");
                    }
                })
                .catch(() => {});
        }
    });

    renderQuestion();
    updateTimer();
    setInterval(updateTimer, 1000);
})();

