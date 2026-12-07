import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./main.css";
import "htmx.org";
import Alpine from "alpinejs";
import intersect from "@alpinejs/intersect";
Alpine.plugin(intersect);

Alpine.data("dropdown", (config) => ({
	open: false,
	focusIdx: 0,
	ready: false,
	choices: config.choices || [],
	selected: config.selected || "",
	placeholder: config.placeholder || "Select...",
	onChangeFn: config.onChangeFn || function () {},
	init() {
		const idx = this.choices.findIndex((o) => o[0] === this.selected);
		this.focusIdx = idx >= 0 ? idx : 0;
		this.ready = true;
	},
	displayLabel() {
		const found = this.choices.find((o) => o[0] === this.selected);
		return found ? found[1] : this.placeholder;
	},
	openAndFocus(idx) {
		this.open = true;
		this.focusIdx = idx;
		this.$nextTick(() => this.$refs.listbox?.focus?.());
	},
	moveFocus(delta) {
		if (!this.open) return;
		const n = this.choices.length;
		if (n === 0) return;
		let i = this.focusIdx;
		for (let step = 0; step < n; step++) {
			i = (i + delta + n) % n;
			if (this.choices[i][2] !== true) {
				this.focusIdx = i;
				break;
			}
		}
	},
	selectByIndex(idx) {
		const opt = this.choices[idx];
		if (!opt || opt[2] === true) return;
		this.selected = opt[0];
		this.open = false;
		this.$nextTick(() => {
			const hidden = this.$el.querySelector('input[type=hidden]');
			if (hidden) {
				hidden.dispatchEvent(new Event("input", { bubbles: true }));
				hidden.dispatchEvent(new Event("change", { bubbles: true }));
			}
			this.onChangeFn();
		});
	},
	selectFocused() {
		this.selectByIndex(this.focusIdx);
	},
}));

// fullscreen toggle controller.
const FS_STORAGE_KEY = "ts_fullscreen";

function _isInBrowserFS() {
	return (
		document.fullscreenElement != null ||
		document.webkitFullscreenElement != null
	);
}

function _safePromise(result) {
	return result && typeof result.then === "function"
		? result.catch(() => {})
		: Promise.resolve();
}

function _requestFS() {
	const el = document.documentElement;
	const fn = el.requestFullscreen || el.webkitRequestFullscreen;
	if (typeof fn === "function") {
		return _safePromise(fn.call(el));
	}
	return Promise.resolve();
}

function _exitFS() {
	const fn = document.exitFullscreen || document.webkitExitFullscreen;
	if (typeof fn === "function" && _isInBrowserFS()) {
		return _safePromise(fn.call(document));
	}
	return Promise.resolve();
}

Alpine.data("fullscreenToggle", () => ({
	enabled: localStorage.getItem(FS_STORAGE_KEY) === "1",
	inBrowserFS: _isInBrowserFS(),
	_exitInitiatedByUs: false,
	init() {
		const onChange = () => {
			this.inBrowserFS = _isInBrowserFS();
			// Browser-initiated exit (Esc) while flag was set — clean up our state.
			if (!this.inBrowserFS && this.enabled && !this._exitInitiatedByUs) {
				this.enabled = false;
				localStorage.removeItem(FS_STORAGE_KEY);
				document.body.classList.remove("fullscreen-mode");
			}
			this._exitInitiatedByUs = false;
		};
		document.addEventListener("fullscreenchange", onChange);
		document.addEventListener("webkitfullscreenchange", onChange);
	},
	toggle() {
		if (this.enabled) {
			this._exitInitiatedByUs = true;
			this.enabled = false;
			localStorage.removeItem(FS_STORAGE_KEY);
			document.body.classList.remove("fullscreen-mode");
			_exitFS();
		} else {
			this.enabled = true;
			localStorage.setItem(FS_STORAGE_KEY, "1");
			document.body.classList.add("fullscreen-mode");
			_requestFS();
		}
	},
	reEnter() {
		_requestFS();
	},
	showReEnterPill() {
		return this.enabled && !this.inBrowserFS;
	},
}));

window.Alpine = Alpine;
Alpine.start();
if (document.getElementById("constellation")) {
	import("./particles.js").then(({ initConstellation }) => initConstellation());
}
if (document.querySelector("[data-charts]")) {
	import("./charts.js").then(({ Chart }) => {
		document.querySelectorAll("[data-chart]").forEach((el) => {
			const type = el.dataset.chart;
			const dataId = el.dataset.chartData;
			const dataEl = document.getElementById(dataId);
			if (!dataEl) return;
			const data = JSON.parse(dataEl.textContent);
			if (
				!data.datasets ||
				!data.datasets[0] ||
				data.datasets[0].data.every((v) => v === 0)
			)
				return;

			const canvas = el.querySelector("canvas");
			if (!canvas) return;

			const options =
				type === "doughnut"
					? {
							cutout: "65%",
							responsive: true,
							maintainAspectRatio: true,
							plugins: {
								legend: {
									position: "bottom",
									labels: {
										padding: 12,
										usePointStyle: true,
										pointStyle: "circle",
									},
								},
							},
						}
					: {
							responsive: true,
							maintainAspectRatio: true,
							scales: {
								x: { grid: { display: false } },
								y: {
									beginAtZero: true,
									ticks: { stepSize: 1, precision: 0 },
								},
							},
							plugins: { legend: { display: false } },
						};

			new Chart(canvas.getContext("2d"), { type, data, options });
		});
	});
}
