(function () {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    // 1. Smooth number-counting animation for primary [data-count] stats
    document.querySelectorAll("[data-count]").forEach((el) => {
        const target = parseFloat(el.getAttribute("data-count"));
        if (Number.isNaN(target) || reducedMotion) return;
        const isFloat = String(el.getAttribute("data-count")).includes(".");
        const duration = 500;
        const start = performance.now();
        function step(now) {
            const progress = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - progress, 3);
            const val = target * eased;
            el.textContent = isFloat ? val.toFixed(1) : Math.round(val);
            if (progress < 1) requestAnimationFrame(step);
            else el.textContent = el.getAttribute("data-count");
        }
        requestAnimationFrame(step);
    });

    // 2. Submit button loading spinner (skip active exam form)
    document.querySelectorAll("form").forEach((form) => {
        if (form.id === "submitExamForm") return;
        form.addEventListener("submit", () => {
            const btn = form.querySelector('button[type="submit"]');
            if (btn && !btn.dataset.noLoading && form.checkValidity()) {
                btn.disabled = true;
                const orig = btn.innerHTML;
                btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>Processing...';
                setTimeout(() => {
                    btn.disabled = false;
                    btn.innerHTML = orig;
                }, 4000);
            }
        });
    });

    // 3. Auto-dismiss info/success flash alerts gently
    document.querySelectorAll(".ep-alert.alert-success, .ep-alert.alert-info").forEach((alertEl) => {
        setTimeout(() => {
            if (window.bootstrap && bootstrap.Alert) {
                bootstrap.Alert.getOrCreateInstance(alertEl).close();
            }
        }, 5000);
    });
})();
