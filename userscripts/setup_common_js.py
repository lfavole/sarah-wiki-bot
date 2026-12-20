#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup_common_js.py
Déploie de manière sûre (verrouillage optimiste) le script MediaWiki:Common.js
sur le Wiki local (sarah-wiki.lfavole.fr) et sur Fandom (sarah.fandom.com/fr) :
- Met en cache les dernières valeurs (localStorage + sessionStorage) et les
  restaure au plus tôt dès le chargement du script (avant le premier rendu via
  passe synchrone + MutationObserver).
- Charge les vues et statistiques mises à jour dès l'ouverture de la page,
  effectue un second appel 3 secondes après pour calculer rapidement la
  variation par seconde, puis interroge l'API toutes les 15 secondes.
- Interpole chaque seconde entre deux appels API avec adaptation du rythme à la
  hausse et à la baisse, sans jamais revenir en arrière sauf erreur manifeste
  (> 15 % de la variation observée), et continue de défiler selon la variation
  apprise en cas de perte de connexion internet.
- Met en évidence dynamiquement le jour actuel dans le calendrier des sorties.
- Anime les compteurs par chiffres défilants en gérant les largeurs variables
  de chiffres et l'accessibilité (lecteurs d'écran + prefers-reduced-motion).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userscripts.client import MediaWikiClient

COMMON_JS_CODE = r"""/* ==========================================================================
   Actualisation dynamique en direct des statistiques YouTube (Sara'h Wiki)
   - Cache localStorage / sessionStorage restauré avant le premier rendu
   - Chargement immédiat, second appel 3 s après pour capter la variation/s,
     puis appels API toutes les 15 s
   - Interpolation chaque seconde (continue hors ligne selon la variation apprise)
   - Aucun retour en arrière sauf erreur manifeste (> 15 % de la variation)
   - Surbrillance dynamique du jour actuel dans le calendrier des sorties
   - Animation par chiffres défilants adaptative et accessible
   ========================================================================== */
(function (mw, $) {
	'use strict';

	var BOOTSTRAP_DELAY_MS = 3000;
	var REFRESH_INTERVAL_MS = 15000;
	var INTERP_TICK_MS = 1000;
	var ANIM_DURATION_MS = 420;
	var MANIFEST_ERROR_RATIO = 0.15;
	var MIN_MANIFEST_ERROR_UNITS = 3;
	var MAX_CACHE_EXTRAP_MS = 30000;
	var STALE_API_CACHE_MS = 90000;
	var CACHE_SAVE_THROTTLE_MS = 2000;
	var MAX_CACHED_VIDEOS = 80;
	var CHANNEL_CACHE_KEY = 'sarahWikiChannelStats_v1';
	var VIDEO_CACHE_KEY = 'sarahWikiVideoStats_v1';
	var CAL_MONTH_NAMES = ['Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Juin', 'Juil', 'Août', 'Sep', 'Oct', 'Nov', 'Déc'];
	var LOCAL_HOST = 'sarah-wiki.lfavole.fr';
	var REMOTE_API_URL = 'https://' + LOCAL_HOST + '/api.php';

	function prefersReducedMotion() {
		return Boolean(
			window.matchMedia &&
			window.matchMedia('(prefers-reduced-motion: reduce)').matches
		);
	}

	function formatNumberFr(num) {
		var n = Math.round(Number(num));
		if (!isFinite(n) || n < 0) {
			return null;
		}
		return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
	}

	function parseDigitsFromText(text) {
		if (!text) {
			return null;
		}
		var cleaned = String(text).replace(/[^\d]/g, '');
		if (!cleaned) {
			return null;
		}
		var val = parseInt(cleaned, 10);
		return isFinite(val) ? val : null;
	}

	function extractVideoIdFromUrl(href) {
		if (!href) {
			return null;
		}
		var m = String(href).match(/(?:[?&]v=|youtu\.be\/|\/shorts\/)([A-Za-z0-9_-]{11})/);
		return m ? m[1] : null;
	}

	function getApiEndpoint() {
		var host = (window.location && window.location.hostname) ? window.location.hostname : '';
		if (host === LOCAL_HOST) {
			return {
				url: (mw.util && mw.util.wikiScript) ? mw.util.wikiScript('api') : '/api.php',
				crossOrigin: false
			};
		}
		return {
			url: REMOTE_API_URL,
			crossOrigin: true
		};
	}

	function fetchApiJson(params, onSuccess, onComplete) {
		var endpoint = getApiEndpoint();
		var queryParts = [];
		var key;
		var finished = false;

		function finish(data) {
			if (finished) {
				return;
			}
			finished = true;
			if (data && onSuccess) {
				onSuccess(data);
			}
			if (onComplete) {
				onComplete(Boolean(data));
			}
		}

		params.format = 'json';
		if (endpoint.crossOrigin) {
			params.origin = '*';
		}

		for (key in params) {
			if (Object.prototype.hasOwnProperty.call(params, key) && params[key] !== undefined && params[key] !== null) {
				queryParts.push(encodeURIComponent(key) + '=' + encodeURIComponent(String(params[key])));
			}
		}

		var fullUrl = endpoint.url + '?' + queryParts.join('&');

		if (window.fetch) {
			window.fetch(fullUrl, {
				method: 'GET',
				mode: endpoint.crossOrigin ? 'cors' : 'same-origin',
				credentials: endpoint.crossOrigin ? 'omit' : 'same-origin',
				cache: 'no-store'
			}).then(function (resp) {
				if (!resp.ok) {
					return null;
				}
				return resp.json();
			}).then(function (data) {
				finish(data);
			})['catch'](function () {
				finish(null);
			});
			return;
		}

		var xhr = new XMLHttpRequest();
		xhr.open('GET', fullUrl, true);
		xhr.onreadystatechange = function () {
			if (xhr.readyState === 4) {
				if (xhr.status >= 200 && xhr.status < 300) {
					try {
						finish(JSON.parse(xhr.responseText));
						return;
					} catch (e) {
						// Ignorer les réponses JSON invalides
					}
				}
				finish(null);
			}
		};
		xhr.onerror = function () {
			finish(null);
		};
		xhr.ontimeout = function () {
			finish(null);
		};
		xhr.send();
	}

	function buildDigitSequence(fromChar, toChar, goingUp) {
		var fromD = parseInt(fromChar, 10);
		var toD = parseInt(toChar, 10);
		var seq = [];
		var cur;
		var guard = 0;

		if (!isFinite(fromD) || !isFinite(toD) || fromD === toD) {
			return [toChar];
		}

		if (goingUp) {
			cur = fromD;
			seq.push(String(cur));
			while (cur !== toD && guard < 12) {
				cur = (cur + 1) % 10;
				seq.push(String(cur));
				guard++;
			}
			return seq;
		}

		cur = toD;
		seq.push(String(cur));
		while (cur !== fromD && guard < 12) {
			cur = (cur + 1) % 10;
			seq.push(String(cur));
			guard++;
		}
		return seq;
	}

	function alignDigitArray(oldStr, newStr) {
		var oldDigits = [];
		var newChars = [];
		var i;

		for (i = 0; i < oldStr.length; i++) {
			if (/\d/.test(oldStr.charAt(i))) {
				oldDigits.push(oldStr.charAt(i));
			}
		}

		var newDigitCount = 0;
		for (i = 0; i < newStr.length; i++) {
			if (/\d/.test(newStr.charAt(i))) {
				newDigitCount++;
			}
		}

		var dIdx = 0;
		for (i = 0; i < newStr.length; i++) {
			var ch = newStr.charAt(i);
			if (/\d/.test(ch)) {
				var fromRight = newDigitCount - 1 - dIdx;
				var oldPos = oldDigits.length - 1 - fromRight;
				newChars.push({
					type: 'digit',
					fromChar: oldPos >= 0 ? oldDigits[oldPos] : '0',
					toChar: ch
				});
				dIdx++;
			} else {
				newChars.push({
					type: 'sep',
					text: ch
				});
			}
		}
		return newChars;
	}

	var _memChannelCache = null;
	var _memVideoCache = null;

	function readStorageJson(key) {
		var stores = [];
		var i;
		try {
			if (window.localStorage) {
				stores.push(window.localStorage);
			}
		} catch (e1) {
			// Stockage local indisponible
		}
		try {
			if (window.sessionStorage) {
				stores.push(window.sessionStorage);
			}
		} catch (e2) {
			// Stockage de session indisponible
		}

		for (i = 0; i < stores.length; i++) {
			try {
				var raw = stores[i].getItem(key);
				if (raw) {
					var parsed = JSON.parse(raw);
					if (parsed && typeof parsed === 'object') {
						return parsed;
					}
				}
			} catch (e3) {
				// Ignorer les entrées invalides
			}
		}
		return null;
	}

	function writeStorageJson(key, obj) {
		var serialized;
		try {
			serialized = JSON.stringify(obj);
		} catch (e0) {
			return;
		}
		try {
			if (window.localStorage) {
				window.localStorage.setItem(key, serialized);
			}
		} catch (e1) {
			// Quota ou mode privé
		}
		try {
			if (window.sessionStorage) {
				window.sessionStorage.setItem(key, serialized);
			}
		} catch (e2) {
			// Quota ou mode privé
		}
	}

	function loadChannelCache() {
		if (_memChannelCache) {
			return _memChannelCache;
		}
		var data = readStorageJson(CHANNEL_CACHE_KEY);
		_memChannelCache = (data && typeof data === 'object') ? data : {};
		return _memChannelCache;
	}

	function saveChannelMetric(metricKey, tracker, nowMs) {
		if (!tracker || tracker.lastApiVal === null) {
			return;
		}
		var store = loadChannelCache();
		store[metricKey] = {
			val: tracker.lastApiVal,
			apiTime: tracker.lastApiTime || nowMs,
			baseRate: tracker.baseRate || 0,
			displayedVal: tracker.displayedVal !== null ? tracker.displayedVal : tracker.lastApiVal,
			floatVal: tracker.floatVal !== null ? tracker.floatVal : tracker.lastApiVal,
			updatedAt: nowMs
		};
		_memChannelCache = store;
		writeStorageJson(CHANNEL_CACHE_KEY, store);
	}

	function loadVideoCache() {
		if (_memVideoCache) {
			return _memVideoCache;
		}
		var data = readStorageJson(VIDEO_CACHE_KEY);
		if (!data || typeof data !== 'object') {
			data = {};
		}
		if (!data.videos || typeof data.videos !== 'object') {
			data.videos = {};
		}
		if (!data.pages || typeof data.pages !== 'object') {
			data.pages = {};
		}
		_memVideoCache = data;
		return _memVideoCache;
	}

	function pruneVideoCacheIfNeeded(store) {
		var keys = [];
		var k;
		for (k in store.videos) {
			if (Object.prototype.hasOwnProperty.call(store.videos, k)) {
				keys.push(k);
			}
		}
		if (keys.length <= MAX_CACHED_VIDEOS) {
			return;
		}
		keys.sort(function (a, b) {
			var ua = (store.videos[a] && store.videos[a].updatedAt) || 0;
			var ub = (store.videos[b] && store.videos[b].updatedAt) || 0;
			return ua - ub;
		});
		var removeCount = keys.length - MAX_CACHED_VIDEOS;
		var i;
		var removedIds = {};
		for (i = 0; i < removeCount; i++) {
			removedIds[keys[i]] = true;
			delete store.videos[keys[i]];
		}
		for (k in store.pages) {
			if (Object.prototype.hasOwnProperty.call(store.pages, k) && removedIds[store.pages[k]]) {
				delete store.pages[k];
			}
		}
	}

	function saveVideoMetric(pageName, videoId, tracker, nowMs) {
		if (!videoId || !tracker || tracker.lastApiVal === null) {
			return;
		}
		var store = loadVideoCache();
		if (pageName) {
			store.pages[pageName] = videoId;
		}
		store.videos[videoId] = {
			val: tracker.lastApiVal,
			apiTime: tracker.lastApiTime || nowMs,
			baseRate: tracker.baseRate || 0,
			displayedVal: tracker.displayedVal !== null ? tracker.displayedVal : tracker.lastApiVal,
			floatVal: tracker.floatVal !== null ? tracker.floatVal : tracker.lastApiVal,
			updatedAt: nowMs
		};
		pruneVideoCacheIfNeeded(store);
		_memVideoCache = store;
		writeStorageJson(VIDEO_CACHE_KEY, store);
	}

	function computeRestoredState(entry, allowExtrapolation, nowMs) {
		if (!entry || entry.val === undefined || entry.val === null) {
			return null;
		}
		var rawApiVal = Number(entry.val);
		if (!isFinite(rawApiVal) || rawApiVal < 0) {
			return null;
		}
		var baseVal = (entry.displayedVal !== undefined && entry.displayedVal !== null && isFinite(Number(entry.displayedVal)))
			? Number(entry.displayedVal)
			: rawApiVal;
		var baseFloat = (entry.floatVal !== undefined && entry.floatVal !== null && isFinite(Number(entry.floatVal)) && Number(entry.floatVal) >= baseVal)
			? Number(entry.floatVal)
			: baseVal;
		var baseRate = (allowExtrapolation && entry.baseRate && isFinite(Number(entry.baseRate)) && Number(entry.baseRate) > 0)
			? Number(entry.baseRate)
			: 0;
		var refTime = Number(entry.updatedAt) || Number(entry.apiTime) || nowMs;
		var ageMs = Math.max(0, nowMs - refTime);
		var extrapSec = (allowExtrapolation && baseRate > 0)
			? (Math.min(ageMs, MAX_CACHE_EXTRAP_MS) / 1000)
			: 0;
		var restoredFloat = baseFloat + (baseRate * extrapSec);
		var restoredInt = Math.floor(restoredFloat);
		var apiAgeMs = entry.apiTime ? Math.max(0, nowMs - Number(entry.apiTime)) : STALE_API_CACHE_MS + 1;
		return {
			entry: entry,
			restoredInt: restoredInt,
			restoredFloat: restoredFloat,
			baseRate: baseRate,
			updatedAgeMs: ageMs,
			isStaleApi: apiAgeMs > STALE_API_CACHE_MS
		};
	}

	function applyPlainRestoreToEl(el, prefix, numVal, suffix, allowLowerThanHtml) {
		if (!el || el.__sarahEarlyRestored || (el.querySelector && el.querySelector('.sarah-odometer'))) {
			return;
		}
		var htmlVal = parseDigitsFromText(el.textContent);
		if (!allowLowerThanHtml && htmlVal !== null && numVal < htmlVal) {
			return;
		}
		var formatted = formatNumberFr(numVal);
		if (!formatted) {
			return;
		}
		el.textContent = (prefix || '') + formatted + (suffix || '');
		el.__sarahEarlyRestored = true;
		el.__sarahCurrentNum = numVal;
	}

	function queryMatchesAndSelf(root, selector) {
		var results = [];
		if (!root || root.nodeType !== 1 && root.nodeType !== 9) {
			return results;
		}
		if (root.nodeType === 1) {
			var matcher = root.matches || root.webkitMatchesSelector || root.msMatchesSelector;
			if (matcher && matcher.call(root, selector)) {
				results.push(root);
			}
		}
		if (root.querySelectorAll) {
			var list = root.querySelectorAll(selector);
			var i;
			for (i = 0; i < list.length; i++) {
				results.push(list[i]);
			}
		}
		return results;
	}

	function restoreChannelElementsInRoot(root, nowMs) {
		var cache = loadChannelCache();
		var i;
		if (cache.views) {
			var vState = computeRestoredState(cache.views, true, nowMs);
			if (vState) {
				var vBadges = queryMatchesAndSelf(root, '.sarah-live-views-badge');
				for (i = 0; i < vBadges.length; i++) {
					applyPlainRestoreToEl(vBadges[i], '👁️ ', vState.restoredInt, ' vues YouTube', false);
				}
				var vPink = queryMatchesAndSelf(root, '#calendrier-top .accueil-badge-pink');
				for (i = 0; i < vPink.length; i++) {
					if (vPink[i].textContent && vPink[i].textContent.indexOf('vues YouTube') !== -1) {
						applyPlainRestoreToEl(vPink[i], '👁️ ', vState.restoredInt, ' vues YouTube', false);
					}
				}
				var vInline = queryMatchesAndSelf(root, '.sarah-live-views');
				for (i = 0; i < vInline.length; i++) {
					applyPlainRestoreToEl(vInline[i], '', vState.restoredInt, '', false);
				}
			}
		}
		if (cache.videos) {
			var vidState = computeRestoredState(cache.videos, false, nowMs);
			if (vidState) {
				var allowVideoLower = vidState.updatedAgeMs <= 86400000;
				var vidBadges = queryMatchesAndSelf(root, '.sarah-live-videos-badge');
				for (i = 0; i < vidBadges.length; i++) {
					applyPlainRestoreToEl(vidBadges[i], '🎬 ', vidState.restoredInt, ' vidéos YouTube', allowVideoLower);
				}
				var vidInline = queryMatchesAndSelf(root, '.sarah-live-videos');
				for (i = 0; i < vidInline.length; i++) {
					applyPlainRestoreToEl(vidInline[i], '', vidState.restoredInt, '', allowVideoLower);
				}
			}
		}
		if (cache.subs) {
			var sState = computeRestoredState(cache.subs, true, nowMs);
			if (sState) {
				var sBadges = queryMatchesAndSelf(root, '.sarah-live-subs-badge');
				for (i = 0; i < sBadges.length; i++) {
					applyPlainRestoreToEl(sBadges[i], '👥 ', sState.restoredInt, ' abonnés', false);
				}
				var sInline = queryMatchesAndSelf(root, '.sarah-live-subs');
				for (i = 0; i < sInline.length; i++) {
					applyPlainRestoreToEl(sInline[i], '', sState.restoredInt, '', false);
				}
			}
		}
	}

	function restoreSongInfoboxInRoot(root, pageName, nowMs) {
		var store = loadVideoCache();
		var videoId = pageName ? store.pages[pageName] : null;
		var entry = videoId ? store.videos[videoId] : null;
		if (!entry) {
			return;
		}
		var state = computeRestoredState(entry, true, nowMs);
		if (!state) {
			return;
		}
		var rows = queryMatchesAndSelf(root, 'tr.infobox-chanson-row');
		var i;
		for (i = 0; i < rows.length; i++) {
			var th = rows[i].querySelector('th.infobox-chanson-label');
			if (!th) {
				continue;
			}
			var label = (th.textContent || '').toLowerCase();
			if (label.indexOf('vues youtube') === -1) {
				continue;
			}
			var td = rows[i].querySelector('td.infobox-chanson-value');
			if (!td) {
				continue;
			}
			var cellText = (td.textContent || '').replace(/^\s+|\s+$/g, '');
			var lower = cellText.toLowerCase();
			if (lower.indexOf('avant suppression') !== -1 || lower.indexOf('supprim') !== -1 || lower.indexOf('archive') !== -1) {
				return;
			}
			var hasEye = cellText.indexOf('\uD83D\uDC41') === 0 || cellText.indexOf('👁') === 0;
			td.__sarahHasEye = hasEye;
			applyPlainRestoreToEl(td, hasEye ? '👁️ ' : '', state.restoredInt, ' vues', false);
		}
	}

	function formatLocalIsoDate(d) {
		var yyyy = String(d.getFullYear());
		var mm = String(d.getMonth() + 1);
		var dd = String(d.getDate());
		if (mm.length < 2) {
			mm = '0' + mm;
		}
		if (dd.length < 2) {
			dd = '0' + dd;
		}
		return yyyy + '-' + mm + '-' + dd;
	}

	function highlightCalendarTodayInRoot(root) {
		var now = new Date();
		var todayIso = formatLocalIsoDate(now);
		var todayLabel = String(now.getDate()) + ' ' + CAL_MONTH_NAMES[now.getMonth()] + ' ' + String(now.getFullYear());
		var i;

		var oldToday = queryMatchesAndSelf(root, 'td.cal-cell-today');
		for (i = 0; i < oldToday.length; i++) {
			if (oldToday[i].getAttribute('data-cal-date') !== todayIso) {
				oldToday[i].className = oldToday[i].className.replace(/\bcal-cell-today\b/g, '').replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
				var oldTarget = oldToday[i].querySelector('[title]') || oldToday[i];
				var oldTitle = oldTarget.getAttribute('title');
				if (oldTitle && oldTitle.indexOf(" • Aujourd'hui") !== -1) {
					oldTarget.setAttribute('title', oldTitle.replace(" • Aujourd'hui", ''));
				}
			}
		}

		var todayCells = queryMatchesAndSelf(root, 'td.cal-cell[data-cal-date="' + todayIso + '"]');
		for (i = 0; i < todayCells.length; i++) {
			var cell = todayCells[i];
			if ((' ' + cell.className + ' ').indexOf(' cal-cell-today ') === -1) {
				cell.className = (cell.className ? cell.className + ' ' : '') + 'cal-cell-today';
			}
			var tipTarget = cell.querySelector('[title]') || cell;
			var curTitle = tipTarget.getAttribute('title') || '';
			if (curTitle && curTitle.indexOf("Aujourd'hui") === -1) {
				var colonIdx = curTitle.indexOf(' : ');
				if (colonIdx !== -1) {
					tipTarget.setAttribute('title', curTitle.slice(0, colonIdx) + " • Aujourd'hui" + curTitle.slice(colonIdx));
				} else {
					tipTarget.setAttribute('title', curTitle + " • Aujourd'hui");
				}
			}
		}

		var badges = queryMatchesAndSelf(root, '.sarah-cal-today-badge');
		for (i = 0; i < badges.length; i++) {
			var nextText = "📍 Aujourd'hui : " + todayLabel;
			if (badges[i].textContent !== nextText) {
				badges[i].textContent = nextText;
			}
		}
	}

	function earlyRestoreInRoot(root, pageName) {
		var nowMs = Date.now();
		restoreChannelElementsInRoot(root, nowMs);
		restoreSongInfoboxInRoot(root, pageName, nowMs);
		highlightCalendarTodayInRoot(root);
	}

	/**
	 * Met à jour un compteur avec animation verticale relative (%) sans valeurs
	 * fixes en px, alignement sur la ligne de base native et couche lecteur
	 * d'écran intacte (.sarah-sr-only + aria-hidden="true").
	 */
	function updateAnimatedCounter($el, prefix, newNum, suffix) {
		if (!$el || !$el.length) {
			return;
		}

		var formattedNew = formatNumberFr(newNum);
		if (!formattedNew) {
			return;
		}

		var el = $el[0];
		var fullText = (prefix || '') + formattedNew + (suffix || '');
		var prevNum = $el.data('sarahCurrentNum');
		if ((prevNum === undefined || prevNum === null) && el.__sarahCurrentNum !== undefined) {
			prevNum = el.__sarahCurrentNum;
		}

		if (prevNum === undefined || prevNum === null) {
			var parsedInitial = parseDigitsFromText($el.text());
			prevNum = (parsedInitial !== null) ? parsedInitial : newNum;
		}

		$el.data('sarahCurrentNum', newNum);
		el.__sarahCurrentNum = newNum;

		if (prefersReducedMotion() || prevNum === newNum) {
			if (el.__sarahAnimTimer) {
				clearTimeout(el.__sarahAnimTimer);
				el.__sarahAnimTimer = null;
			}
			var existingSr = el.querySelector('.sarah-sr-only');
			if (existingSr && prevNum === newNum) {
				existingSr.textContent = fullText;
				return;
			}
			$el.text(fullText);
			return;
		}

		var formattedOld = formatNumberFr(prevNum) || formattedNew;
		var goingUp = newNum >= prevNum;

		if (el.__sarahAnimTimer) {
			clearTimeout(el.__sarahAnimTimer);
			el.__sarahAnimTimer = null;
		}

		var items = alignDigitArray(formattedOld, formattedNew);

		var rootSpan = document.createElement('span');
		rootSpan.className = 'sarah-odometer';

		var srSpan = document.createElement('span');
		srSpan.className = 'sarah-sr-only';
		srSpan.textContent = fullText;
		rootSpan.appendChild(srSpan);

		var visualSpan = document.createElement('span');
		visualSpan.className = 'sarah-odometer-visual';
		visualSpan.setAttribute('aria-hidden', 'true');

		if (prefix) {
			var preSpan = document.createElement('span');
			preSpan.className = 'sarah-odometer-prefix';
			preSpan.textContent = prefix;
			visualSpan.appendChild(preSpan);
		}

		var pendingAnimations = [];
		var k;
		for (k = 0; k < items.length; k++) {
			var item = items[k];
			if (item.type === 'sep') {
				var sepSpan = document.createElement('span');
				sepSpan.className = 'sarah-odometer-sep';
				sepSpan.textContent = item.text;
				visualSpan.appendChild(sepSpan);
				continue;
			}

			if (item.fromChar === item.toChar) {
				var staticSpan = document.createElement('span');
				staticSpan.className = 'sarah-odometer-static';
				staticSpan.textContent = item.toChar;
				visualSpan.appendChild(staticSpan);
				continue;
			}

			var slot = document.createElement('span');
			slot.className = 'sarah-odometer-slot';

			// Sizer invisible en flux : donne la largeur exacte et la ligne de base native
			var sizer = document.createElement('span');
			sizer.className = 'sarah-odometer-sizer';
			sizer.textContent = item.toChar;
			slot.appendChild(sizer);

			var mask = document.createElement('span');
			mask.className = 'sarah-odometer-mask';

			var track = document.createElement('span');
			track.className = 'sarah-odometer-track is-animating';

			var seq = buildDigitSequence(item.fromChar, item.toChar, goingUp);
			var steps = seq.length - 1;
			var startPct = goingUp ? 0 : -(steps * 100);
			var endPct = goingUp ? -(steps * 100) : 0;

			var sIdx;
			for (sIdx = 0; sIdx < seq.length; sIdx++) {
				var digitEl = document.createElement('span');
				digitEl.className = 'sarah-odometer-num';
				digitEl.textContent = seq[sIdx];
				track.appendChild(digitEl);
			}

			track.style.transition = 'none';
			track.style.transform = 'translateY(' + startPct + '%)';

			mask.appendChild(track);
			slot.appendChild(mask);
			visualSpan.appendChild(slot);

			pendingAnimations.push({
				slot: slot,
				track: track,
				toChar: item.toChar,
				endPct: endPct
			});
		}

		if (suffix) {
			var sufSpan = document.createElement('span');
			sufSpan.className = 'sarah-odometer-suffix';
			sufSpan.textContent = suffix;
			visualSpan.appendChild(sufSpan);
		}

		rootSpan.appendChild(visualSpan);

		el.textContent = '';
		el.appendChild(rootSpan);

		if (pendingAnimations.length > 0) {
			void rootSpan.offsetHeight;

			var startAnim = function () {
				var pIdx;
				for (pIdx = 0; pIdx < pendingAnimations.length; pIdx++) {
					var anim = pendingAnimations[pIdx];
					anim.track.style.transition = 'transform ' + ANIM_DURATION_MS + 'ms cubic-bezier(0.22, 1, 0.36, 1)';
					anim.track.style.transform = 'translateY(' + anim.endPct + '%)';
				}

				el.__sarahAnimTimer = window.setTimeout(function () {
					var cIdx;
					for (cIdx = 0; cIdx < pendingAnimations.length; cIdx++) {
						var done = pendingAnimations[cIdx];
						if (!done.slot.parentNode) {
							continue;
						}
						var settled = document.createElement('span');
						settled.className = 'sarah-odometer-static';
						settled.textContent = done.toChar;
						done.slot.parentNode.replaceChild(settled, done.slot);
					}
					el.__sarahAnimTimer = null;
				}, ANIM_DURATION_MS + 40);
			};

			if (window.requestAnimationFrame) {
				window.requestAnimationFrame(function () {
					window.requestAnimationFrame(startAnim);
				});
			} else {
				startAnim();
			}
		}
	}

	/**
	 * Crée ou met à jour un suivi d'interpolation pour un groupe d'éléments DOM
	 * partageant la même métrique (vues chanson, vues chaîne, vidéos, abonnés).
	 */
	function ensureTracker(trackers, key, allowExtrapolation) {
		if (!trackers[key]) {
			trackers[key] = {
				targets: [],
				lastApiVal: null,
				lastApiTime: 0,
				lastTickMs: 0,
				lastSavedMs: 0,
				lastPositiveDelta: 0,
				baseRate: 0,
				displayRate: 0,
				floatVal: null,
				displayedVal: null,
				allowExtrapolation: allowExtrapolation,
				seededFromStaleCache: false
			};
		}
		return trackers[key];
	}

	function seedTrackerFromEntry(tracker, entry, nowMs) {
		if (!tracker || tracker.lastApiVal !== null || !entry) {
			return;
		}
		var state = computeRestoredState(entry, tracker.allowExtrapolation, nowMs);
		if (!state) {
			return;
		}
		var curDisp = tracker.displayedVal;
		var allowLower = !tracker.allowExtrapolation && state.updatedAgeMs <= 86400000;
		if (curDisp !== null && !allowLower && state.restoredInt < curDisp) {
			return;
		}
		tracker.lastApiVal = Number(entry.val);
		tracker.lastApiTime = Number(entry.apiTime) || Number(entry.updatedAt) || nowMs;
		tracker.lastTickMs = nowMs;
		tracker.baseRate = state.baseRate;
		tracker.displayRate = state.baseRate;
		tracker.floatVal = state.restoredFloat;
		tracker.displayedVal = state.restoredInt;
		tracker.seededFromStaleCache = state.isStaleApi;
		renderTrackerValue(tracker, state.restoredInt);
	}

	function registerTarget(tracker, $el, prefix, suffix, titleAttr) {
		var i;
		for (i = 0; i < tracker.targets.length; i++) {
			if (tracker.targets[i].el === $el[0]) {
				return;
			}
		}
		var initialParsed = $el[0].__sarahCurrentNum !== undefined
			? $el[0].__sarahCurrentNum
			: parseDigitsFromText($el.text());
		if (tracker.displayedVal === null && initialParsed !== null) {
			tracker.displayedVal = initialParsed;
			tracker.floatVal = initialParsed;
		}
		tracker.targets.push({
			el: $el[0],
			$el: $el,
			prefix: prefix,
			suffix: suffix,
			titleAttr: titleAttr || null
		});
	}

	function renderTrackerValue(tracker, valInt) {
		var i;
		tracker.displayedVal = valInt;
		for (i = 0; i < tracker.targets.length; i++) {
			var t = tracker.targets[i];
			updateAnimatedCounter(t.$el, t.prefix, valInt, t.suffix);
			if (t.titleAttr) {
				t.$el.attr('title', t.titleAttr);
			}
		}
	}

	function syncTrackerWithApi(tracker, apiVal, nowMs) {
		var numVal = Math.round(Number(apiVal));
		if (!isFinite(numVal) || numVal < 0) {
			return;
		}

		// Premier appel API au chargement (ou après un cache plus ancien que 90 s) :
		// synchronisation directe en douceur vers la vraie valeur live
		if (tracker.lastApiVal === null || tracker.seededFromStaleCache) {
			tracker.seededFromStaleCache = false;
			tracker.lastApiVal = numVal;
			tracker.lastApiTime = nowMs;
			tracker.lastTickMs = nowMs;
			tracker.floatVal = numVal;
			tracker.baseRate = 0;
			tracker.displayRate = 0;
			if (tracker.displayedVal !== numVal) {
				renderTrackerValue(tracker, numVal);
			}
			return;
		}

		var dtSec = Math.max(1, (nowMs - tracker.lastApiTime) / 1000);
		var intervalSec = REFRESH_INTERVAL_MS / 1000;
		var apiDelta = numVal - tracker.lastApiVal;
		var observedRate = apiDelta > 0 ? (apiDelta / dtSec) : 0;

		if (apiDelta > 0) {
			tracker.lastPositiveDelta = apiDelta;
		}

		if (!tracker.allowExtrapolation) {
			tracker.lastApiVal = numVal;
			tracker.lastApiTime = nowMs;
			tracker.lastTickMs = nowMs;
			tracker.floatVal = numVal;
			tracker.baseRate = 0;
			tracker.displayRate = 0;
			if (numVal !== tracker.displayedVal) {
				renderTrackerValue(tracker, numVal);
			}
			return;
		}

		// Lissage EMA sur la vitesse réelle observée entre appels API (baseRate)
		var nextBaseRate = tracker.baseRate > 0
			? (0.3 * tracker.baseRate + 0.7 * observedRate)
			: observedRate;
		if (apiDelta === 0 && tracker.displayedVal >= numVal) {
			nextBaseRate = 0;
		}
		tracker.baseRate = Math.max(0, nextBaseRate);

		var variationRef = apiDelta > 0 ? apiDelta : (tracker.lastPositiveDelta || 0);
		var manifestThreshold = Math.max(MIN_MANIFEST_ERROR_UNITS, variationRef * MANIFEST_ERROR_RATIO);

		var curDisplayed = tracker.displayedVal !== null ? tracker.displayedVal : numVal;

		if (numVal < curDisplayed) {
			var overshoot = curDisplayed - numVal;
			if (overshoot > manifestThreshold) {
				// Erreur manifeste (> 15 % de la variation) : retour à la valeur API réelle
				tracker.floatVal = numVal;
				tracker.displayRate = tracker.baseRate;
				renderTrackerValue(tracker, numVal);
			} else {
				// Dépassement mineur : ne pas reculer, ralentir ou mettre en pause
				tracker.floatVal = curDisplayed;
				if (tracker.baseRate > 0) {
					var futureTarget = numVal + (tracker.baseRate * intervalSec);
					var headroom = Math.max(0, futureTarget - curDisplayed);
					tracker.displayRate = headroom / intervalSec;
				} else {
					tracker.displayRate = 0;
				}
			}
		} else {
			// Valeur API >= valeur affichée : rattraper l'écart en douceur et adapter à la hausse
			var curFloat = (tracker.floatVal !== null && tracker.floatVal >= curDisplayed)
				? tracker.floatVal
				: curDisplayed;
			var deficit = Math.max(0, numVal - curFloat);
			var catchupRate = deficit / intervalSec;
			tracker.floatVal = curFloat;
			tracker.displayRate = tracker.baseRate + catchupRate;
		}

		tracker.lastApiVal = numVal;
		tracker.lastApiTime = nowMs;
		tracker.lastTickMs = nowMs;
	}

	function stepTrackerInterpolation(tracker, nowMs) {
		if (!tracker.allowExtrapolation || tracker.lastApiVal === null) {
			tracker.lastTickMs = nowMs;
			return false;
		}

		// Pendant l'intervalle normal (<= 15 s), suivre displayRate (qui intègre
		// le rattrapage ou une pause ponctuelle). Si la connexion est perdue au-delà
		// de cet intervalle, continuer indéfiniment selon la variation apprise (baseRate).
		var elapsedSinceApi = nowMs - tracker.lastApiTime;
		var activeRate = elapsedSinceApi <= REFRESH_INTERVAL_MS
			? tracker.displayRate
			: tracker.baseRate;

		if (!activeRate || activeRate <= 0) {
			tracker.lastTickMs = nowMs;
			return false;
		}

		var dt = Math.max(0, Math.min(10.0, (nowMs - tracker.lastTickMs) / 1000));
		tracker.lastTickMs = nowMs;
		if (dt <= 0) {
			return false;
		}

		tracker.floatVal += activeRate * dt;
		var nextInt = Math.floor(tracker.floatVal);

		if (nextInt > tracker.displayedVal) {
			renderTrackerValue(tracker, nextInt);
			return true;
		}
		return false;
	}

	function inspectSongInfobox($content) {
		var $infobox = $content.find('table.infobox-chanson').first();
		if (!$infobox.length) {
			return null;
		}

		var reuploadIds = {};
		var clipId = null;
		var youtubeLinkId = null;
		var lyricsId = null;
		var musicId = null;
		var $viewsCell = null;
		var $insertBeforeRow = null;
		var skipHistorical = false;

		$infobox.find('tr.infobox-chanson-row').each(function () {
			var $row = $(this);
			var label = $.trim($row.find('th.infobox-chanson-label').text()).toLowerCase();
			var $valCell = $row.find('td.infobox-chanson-value').first();
			if (!$valCell.length) {
				return;
			}

			if (label.indexOf('reupload') !== -1 || label.indexOf('archive') !== -1) {
				$valCell.find('a[href]').each(function () {
					var rid = extractVideoIdFromUrl(this.href);
					if (rid) {
						reuploadIds[rid] = true;
					}
				});
			}

			if (label.indexOf('vues youtube') !== -1) {
				$viewsCell = $valCell;
				var txt = $.trim($valCell.text()).toLowerCase();
				if (txt.indexOf('avant suppression') !== -1 || txt.indexOf('supprim') !== -1 || txt.indexOf('archive') !== -1) {
					skipHistorical = true;
				}
			}

			if (label.indexOf('clip officiel') !== -1) {
				if (!$insertBeforeRow) {
					$insertBeforeRow = $row;
				}
				$valCell.find('a[href]').each(function () {
					var cid = extractVideoIdFromUrl(this.href);
					if (cid && !clipId) {
						clipId = cid;
					}
				});
			} else if (label.indexOf('vidéo youtube') !== -1) {
				if (!$insertBeforeRow) {
					$insertBeforeRow = $row;
				}
				$valCell.find('a[href]').each(function () {
					var yid = extractVideoIdFromUrl(this.href);
					if (yid && !youtubeLinkId) {
						youtubeLinkId = yid;
					}
				});
			} else if (label.indexOf('vidéo paroles') !== -1) {
				if (!$insertBeforeRow) {
					$insertBeforeRow = $row;
				}
				$valCell.find('a[href]').each(function () {
					var lid = extractVideoIdFromUrl(this.href);
					if (lid && !lyricsId) {
						lyricsId = lid;
					}
				});
			} else if (label.indexOf('youtube music') !== -1) {
				if (!$insertBeforeRow) {
					$insertBeforeRow = $row;
				}
				var cellTxt = $.trim($valCell.text()).toLowerCase();
				if (cellTxt.indexOf('reupload') === -1 && cellTxt.indexOf('archive') === -1) {
					$valCell.find('a[href]').each(function () {
						var mid = extractVideoIdFromUrl(this.href);
						if (mid && !musicId) {
							musicId = mid;
						}
					});
				}
			}
		});

		if (skipHistorical) {
			return null;
		}

		var candidateId = clipId || youtubeLinkId || lyricsId || musicId;
		if (!candidateId || reuploadIds[candidateId]) {
			return null;
		}

		return {
			videoId: candidateId,
			$infobox: $infobox,
			$viewsCell: $viewsCell,
			$insertBeforeRow: $insertBeforeRow
		};
	}

	function ensureSongViewsTarget(songCtx, trackers) {
		if (!songCtx.$viewsCell || !songCtx.$viewsCell.length) {
			var $tr = $('<tr class="infobox-chanson-row"></tr>');
			var $th = $('<th class="infobox-chanson-label"></th>').text('Vues YouTube');
			var $td = $('<td class="infobox-chanson-value infobox-chanson-value-bold"></td>');
			$tr.append($th).append($td);

			if (songCtx.$insertBeforeRow && songCtx.$insertBeforeRow.length) {
				$tr.insertBefore(songCtx.$insertBeforeRow);
			} else {
				songCtx.$infobox.find('tbody').first().append($tr);
			}
			$td.data('sarahCurrentNum', 0);
			songCtx.$viewsCell = $td;
		}

		var hasEye = songCtx.$viewsCell.data('sarahHasEye');
		if (hasEye === undefined && songCtx.$viewsCell[0].__sarahHasEye !== undefined) {
			hasEye = songCtx.$viewsCell[0].__sarahHasEye;
		}
		if (hasEye === undefined) {
			var initialText = $.trim(songCtx.$viewsCell.text());
			hasEye = initialText.indexOf('\uD83D\uDC41') === 0 || initialText.indexOf('👁') === 0;
			songCtx.$viewsCell.data('sarahHasEye', hasEye);
			songCtx.$viewsCell[0].__sarahHasEye = hasEye;
		}

		var tracker = ensureTracker(trackers, 'songViews', true);
		registerTarget(
			tracker,
			songCtx.$viewsCell,
			hasEye ? '👁️ ' : '',
			' vues',
			'Vues YouTube actualisées en direct (interpolation par seconde, appel API toutes les 15 s)'
		);
		return tracker;
	}

	function collectChannelTrackers($content, trackers, isMainPage) {
		var viewsTracker = ensureTracker(trackers, 'channelViews', true);
		var $viewsBadges = $content.find('.sarah-live-views-badge');
		if ($viewsBadges.length) {
			$viewsBadges.each(function () {
				registerTarget(viewsTracker, $(this), '👁️ ', ' vues YouTube');
			});
		} else if (isMainPage) {
			$content.find('#calendrier-top .accueil-badge-pink').each(function () {
				var txt = $(this).text();
				if (txt.indexOf('vues YouTube') !== -1) {
					registerTarget(viewsTracker, $(this), '👁️ ', ' vues YouTube');
				}
			});
		}
		$content.find('.sarah-live-views').each(function () {
			registerTarget(viewsTracker, $(this), '', '');
		});

		var videosTracker = ensureTracker(trackers, 'channelVideos', false);
		$content.find('.sarah-live-videos-badge').each(function () {
			registerTarget(videosTracker, $(this), '🎬 ', ' vidéos YouTube');
		});
		$content.find('.sarah-live-videos').each(function () {
			registerTarget(videosTracker, $(this), '', '');
		});

		var subsTracker = ensureTracker(trackers, 'channelSubs', true);
		$content.find('.sarah-live-subs-badge').each(function () {
			registerTarget(subsTracker, $(this), '👥 ', ' abonnés');
		});
		$content.find('.sarah-live-subs').each(function () {
			registerTarget(subsTracker, $(this), '', '');
		});
	}

	function hasChannelWidgets($content, isMainPage) {
		if (isMainPage) {
			return true;
		}
		return $content.find(
			'.sarah-live-views-badge, .sarah-live-videos-badge, .sarah-live-subs-badge, ' +
			'.sarah-live-views, .sarah-live-videos, .sarah-live-subs'
		).length > 0;
	}

	function initLiveStats($content) {
		if (mw.config.get('wgAction') !== 'view' || mw.config.get('wgNamespaceNumber') !== 0) {
			return;
		}

		var pageName = mw.config.get('wgPageName') || '';
		var isMainPage = Boolean(mw.config.get('wgIsMainPage')) ||
			pageName === 'Accueil' ||
			pageName === "Wiki_Sara'h";

		if ($content && $content[0]) {
			highlightCalendarTodayInRoot($content[0]);
		}

		var songCtx = inspectSongInfobox($content);
		var needChannel = hasChannelWidgets($content, isMainPage);

		if (!songCtx && !needChannel) {
			return;
		}

		if (window.__sarahLiveBootstrapTimer) {
			clearTimeout(window.__sarahLiveBootstrapTimer);
			window.__sarahLiveBootstrapTimer = null;
		}
		if (window.__sarahLiveFallbackTimer) {
			clearTimeout(window.__sarahLiveFallbackTimer);
			window.__sarahLiveFallbackTimer = null;
		}
		if (window.__sarahLiveStatsTimer) {
			clearInterval(window.__sarahLiveStatsTimer);
			window.__sarahLiveStatsTimer = null;
		}
		if (window.__sarahLiveInterpTimer) {
			clearInterval(window.__sarahLiveInterpTimer);
			window.__sarahLiveInterpTimer = null;
		}

		var nowSeedMs = Date.now();
		var trackers = {};

		if (needChannel) {
			collectChannelTrackers($content, trackers, isMainPage);
			var chCache = loadChannelCache();
			if (trackers.channelViews && chCache.views) {
				seedTrackerFromEntry(trackers.channelViews, chCache.views, nowSeedMs);
			}
			if (trackers.channelVideos && chCache.videos) {
				seedTrackerFromEntry(trackers.channelVideos, chCache.videos, nowSeedMs);
			}
			if (trackers.channelSubs && chCache.subs) {
				seedTrackerFromEntry(trackers.channelSubs, chCache.subs, nowSeedMs);
			}
		}

		if (songCtx) {
			var vidStore = loadVideoCache();
			if (pageName) {
				vidStore.pages[pageName] = songCtx.videoId;
				writeStorageJson(VIDEO_CACHE_KEY, vidStore);
			}
			if (vidStore.videos[songCtx.videoId]) {
				var cachedSongTracker = ensureSongViewsTarget(songCtx, trackers);
				seedTrackerFromEntry(cachedSongTracker, vidStore.videos[songCtx.videoId], nowSeedMs);
			}
		}

		function persistAll(force) {
			var nowMs = Date.now();
			var map = [
				['channelViews', 'views'],
				['channelVideos', 'videos'],
				['channelSubs', 'subs']
			];
			var i;
			for (i = 0; i < map.length; i++) {
				var tr = trackers[map[i][0]];
				if (tr && tr.lastApiVal !== null && (force || (nowMs - tr.lastSavedMs >= CACHE_SAVE_THROTTLE_MS))) {
					saveChannelMetric(map[i][1], tr, nowMs);
					tr.lastSavedMs = nowMs;
				}
			}
			if (songCtx && trackers.songViews && trackers.songViews.lastApiVal !== null) {
				var st = trackers.songViews;
				if (force || (nowMs - st.lastSavedMs >= CACHE_SAVE_THROTTLE_MS)) {
					saveVideoMetric(pageName, songCtx.videoId, st, nowMs);
					st.lastSavedMs = nowMs;
				}
			}
		}

		var inFlightSong = false;
		var inFlightChannel = false;
		var bootstrapCompleted = false;
		var bootstrapScheduled = false;

		function onFirstSampleReceived() {
			if (bootstrapCompleted || bootstrapScheduled) {
				return;
			}
			bootstrapScheduled = true;
			window.__sarahLiveBootstrapTimer = window.setTimeout(function () {
				window.__sarahLiveBootstrapTimer = null;
				bootstrapCompleted = true;
				refreshAll(false);
				if (!window.__sarahLiveStatsTimer) {
					window.__sarahLiveStatsTimer = window.setInterval(function () {
						refreshAll(false);
					}, REFRESH_INTERVAL_MS);
				}
			}, BOOTSTRAP_DELAY_MS);
		}

		function refreshAll(forceImmediate) {
			if (!forceImmediate && document.visibilityState === 'hidden') {
				return;
			}

			if (songCtx && !inFlightSong) {
				inFlightSong = true;
				fetchApiJson({
					action: 'sarahvideoviews',
					id: songCtx.videoId
				}, function (data) {
					if (data && data.sarahvideoviews && data.sarahvideoviews.viewCount !== undefined) {
						var songTracker = ensureSongViewsTarget(songCtx, trackers);
						var nowMs = Date.now();
						syncTrackerWithApi(songTracker, data.sarahvideoviews.viewCount, nowMs);
						saveVideoMetric(pageName, songCtx.videoId, songTracker, nowMs);
						songTracker.lastSavedMs = nowMs;
						onFirstSampleReceived();
					}
				}, function () {
					inFlightSong = false;
				});
			}

			if (needChannel && !inFlightChannel) {
				inFlightChannel = true;
				fetchApiJson({
					action: 'sarahchannelstats'
				}, function (data) {
					if (data && data.sarahchannelstats) {
						var st = data.sarahchannelstats;
						var nowMs = Date.now();
						var gotAny = false;
						if (st.viewCount !== undefined && st.viewCount !== null && trackers.channelViews) {
							syncTrackerWithApi(trackers.channelViews, st.viewCount, nowMs);
							saveChannelMetric('views', trackers.channelViews, nowMs);
							trackers.channelViews.lastSavedMs = nowMs;
							gotAny = true;
						}
						if (st.videoCount !== undefined && st.videoCount !== null && trackers.channelVideos) {
							syncTrackerWithApi(trackers.channelVideos, st.videoCount, nowMs);
							saveChannelMetric('videos', trackers.channelVideos, nowMs);
							trackers.channelVideos.lastSavedMs = nowMs;
							gotAny = true;
						}
						if (st.subscriberCount !== undefined && st.subscriberCount !== null && trackers.channelSubs) {
							syncTrackerWithApi(trackers.channelSubs, st.subscriberCount, nowMs);
							saveChannelMetric('subs', trackers.channelSubs, nowMs);
							trackers.channelSubs.lastSavedMs = nowMs;
							gotAny = true;
						}
						if (gotAny) {
							onFirstSampleReceived();
						}
					}
				}, function () {
					inFlightChannel = false;
				});
			}
		}

		function stepAll() {
			if (document.visibilityState === 'hidden') {
				return;
			}
			var nowMs = Date.now();
			var changed = false;
			var key;
			for (key in trackers) {
				if (Object.prototype.hasOwnProperty.call(trackers, key)) {
					if (stepTrackerInterpolation(trackers[key], nowMs)) {
						changed = true;
					}
				}
			}
			if (changed) {
				persistAll(false);
			}
		}

		// Chargement immédiat dès l'ouverture, puis second appel 3 s après le premier
		// échantillon pour déterminer rapidement la variation/s, puis toutes les 15 s.
		// Si le chargement initial échoue (hors ligne), l'intervalle de repli relance
		// la récupération toutes les 15 s ou dès le retour de connexion.
		refreshAll(true);
		window.__sarahLiveInterpTimer = window.setInterval(stepAll, INTERP_TICK_MS);
		window.__sarahLiveFallbackTimer = window.setTimeout(function () {
			window.__sarahLiveFallbackTimer = null;
			if (!bootstrapScheduled && !bootstrapCompleted && !window.__sarahLiveStatsTimer) {
				window.__sarahLiveStatsTimer = window.setInterval(function () {
					refreshAll(false);
				}, REFRESH_INTERVAL_MS);
			}
		}, BOOTSTRAP_DELAY_MS + 2000);

		if (window.__sarahVisibilityHandler && document.removeEventListener) {
			document.removeEventListener('visibilitychange', window.__sarahVisibilityHandler);
		}
		if (document.addEventListener) {
			window.__sarahVisibilityHandler = function () {
				if (document.visibilityState === 'hidden') {
					persistAll(true);
					return;
				}
				var nowMs = Date.now();
				var needRefresh = false;
				var k;
				for (k in trackers) {
					if (Object.prototype.hasOwnProperty.call(trackers, k)) {
						if (!trackers[k].lastApiTime || (nowMs - trackers[k].lastApiTime >= REFRESH_INTERVAL_MS)) {
							needRefresh = true;
						}
						trackers[k].lastTickMs = nowMs;
					}
				}
				if (needRefresh) {
					refreshAll(false);
				}
			};
			document.addEventListener('visibilitychange', window.__sarahVisibilityHandler);
		}

		if (window.__sarahPageHideHandler && window.removeEventListener) {
			window.removeEventListener('pagehide', window.__sarahPageHideHandler);
		}
		if (window.addEventListener) {
			window.__sarahPageHideHandler = function () {
				persistAll(true);
			};
			window.addEventListener('pagehide', window.__sarahPageHideHandler);
		}

		if (window.__sarahOnlineHandler && window.removeEventListener) {
			window.removeEventListener('online', window.__sarahOnlineHandler);
		}
		if (window.addEventListener) {
			window.__sarahOnlineHandler = function () {
				refreshAll(false);
			};
			window.addEventListener('online', window.__sarahOnlineHandler);
		}
	}

	// Passe précoce avant le premier rendu : restaure immédiatement les valeurs
	// en cache et surligne le jour actuel dès l'arrivée des nœuds dans le DOM.
	var earlyObserver = null;
	function stopEarlyObserver() {
		if (earlyObserver) {
			try {
				earlyObserver.disconnect();
			} catch (e) {
				// Ignorer
			}
			earlyObserver = null;
		}
	}

	if (mw.config.get('wgAction') === 'view' && mw.config.get('wgNamespaceNumber') === 0) {
		var earlyPageName = mw.config.get('wgPageName') || '';
		earlyRestoreInRoot(document, earlyPageName);

		if (document.readyState === 'loading' && window.MutationObserver && document.documentElement) {
			earlyObserver = new window.MutationObserver(function (mutations) {
				var m;
				var j;
				for (m = 0; m < mutations.length; m++) {
					var added = mutations[m].addedNodes;
					for (j = 0; j < added.length; j++) {
						var node = added[j];
						if (!node || node.nodeType !== 1) {
							continue;
						}
						var cls = typeof node.className === 'string' ? node.className : '';
						if (
							node.firstElementChild ||
							cls.indexOf('sarah-') !== -1 ||
							cls.indexOf('cal-cell') !== -1 ||
							cls.indexOf('accueil-badge') !== -1
						) {
							earlyRestoreInRoot(node, earlyPageName);
						}
					}
				}
			});
			earlyObserver.observe(document.documentElement, { childList: true, subtree: true });
			if (document.addEventListener) {
				document.addEventListener('DOMContentLoaded', stopEarlyObserver, { once: true });
			}
		}
	}

	mw.hook('wikipage.content').add(function ($content) {
		stopEarlyObserver();
		if ($content && $content[0]) {
			earlyRestoreInRoot($content[0], mw.config.get('wgPageName') || '');
		}
		initLiveStats($content);
	});
}(mediaWiki, jQuery));
"""


def main():
    client = MediaWikiClient(dual_sync=True)
    if not client.login():
        print("Erreur de connexion aux wikis.")
        sys.exit(1)

    target_js = COMMON_JS_CODE.strip() + "\n"

    def _update_js(_current: str, _state: dict) -> str:
        return target_js

    summary = (
        "Cache localStorage/sessionStorage restauré avant le premier rendu "
        "et surbrillance dynamique du jour actuel dans le calendrier"
    )

    ok_local = client.local.safe_update_page("MediaWiki:Common.js", _update_js, summary=summary)
    print("Local MediaWiki:Common.js :", ok_local)

    ok_fandom = client.fandom.safe_update_page("MediaWiki:Common.js", _update_js, summary=summary)
    print("Fandom MediaWiki:Common.js :", ok_fandom)

    if not (ok_local and ok_fandom):
        sys.exit(1)


if __name__ == "__main__":
    main()
