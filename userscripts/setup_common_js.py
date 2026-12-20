#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup_common_js.py
Déploie de manière sûre (verrouillage optimiste) le script MediaWiki:Common.js
sur le Wiki local (sarah-wiki.lfavole.fr) et sur Fandom (sarah.fandom.com/fr) :
- Charge les vues et statistiques mises à jour dès l'ouverture de la page,
  puis interroge l'API toutes les 15 secondes.
- Interpole chaque seconde entre deux appels API avec adaptation du rythme à la
  hausse et à la baisse, sans jamais revenir en arrière sauf erreur manifeste
  (> 15 % de la variation observée).
- Anime les compteurs par chiffres défilants en gérant les largeurs variables
  de chiffres et l'accessibilité (lecteurs d'écran + prefers-reduced-motion).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userscripts.client import MediaWikiClient

COMMON_JS_CODE = r"""/* ==========================================================================
   Actualisation dynamique en direct des statistiques YouTube (Sara'h Wiki)
   - Chargement immédiat dès l'ouverture de la page, appels API toutes les 15 s
   - Interpolation chaque seconde avec adaptation du rythme à la hausse / baisse
   - Aucun retour en arrière sauf erreur manifeste (> 15 % de la variation)
   - Animation par chiffres défilants adaptative et accessible
   ========================================================================== */
(function (mw, $) {
	'use strict';

	var REFRESH_INTERVAL_MS = 15000;
	var INTERP_TICK_MS = 1000;
	var ANIM_DURATION_MS = 420;
	var MAX_EXTRAPOLATION_STALE_MS = 25000;
	var MANIFEST_ERROR_RATIO = 0.15;
	var MIN_MANIFEST_ERROR_UNITS = 3;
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

	function fetchApiJson(params, onSuccess) {
		var endpoint = getApiEndpoint();
		var queryParts = [];
		var key;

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
				if (data) {
					onSuccess(data);
				}
			})['catch'](function () {
				// Échec silencieux si l'API est temporairement indisponible
			});
			return;
		}

		var xhr = new XMLHttpRequest();
		xhr.open('GET', fullUrl, true);
		xhr.onreadystatechange = function () {
			if (xhr.readyState === 4 && xhr.status >= 200 && xhr.status < 300) {
				try {
					onSuccess(JSON.parse(xhr.responseText));
				} catch (e) {
					// Ignorer les réponses JSON invalides
				}
			}
		};
		xhr.send();
	}

	/**
	 * Mesure la largeur naturelle de chaque chiffre ('0'..'9'), la hauteur de
	 * ligne réelle et le décalage vertical exact dans la police effective.
	 */
	function measureDigitMetrics(hostEl) {
		var style = window.getComputedStyle ? window.getComputedStyle(hostEl) : null;
		var fontSig = style ? (style.fontFamily + '|' + style.fontSize + '|' + style.fontWeight) : 'default';

		if (hostEl.__sarahMetrics && hostEl.__sarahMetrics.fontSig === fontSig) {
			return hostEl.__sarahMetrics;
		}

		var probeWrap = document.createElement('span');
		probeWrap.setAttribute('aria-hidden', 'true');
		probeWrap.style.position = 'absolute';
		probeWrap.style.visibility = 'hidden';
		probeWrap.style.pointerEvents = 'none';
		probeWrap.style.whiteSpace = 'nowrap';
		probeWrap.style.fontVariantNumeric = 'tabular-nums';
		probeWrap.style.padding = '0';
		probeWrap.style.margin = '0';
		probeWrap.style.border = '0';

		var probe = document.createElement('span');
		probe.style.display = 'inline-block';
		probe.style.lineHeight = '1.2em';
		probe.style.whiteSpace = 'pre';
		probeWrap.appendChild(probe);

		hostEl.appendChild(probeWrap);

		var widths = {};
		var maxHeight = 16;
		var d;
		for (d = 0; d <= 9; d++) {
			probe.textContent = String(d);
			var rect = probe.getBoundingClientRect();
			var w = rect.width ? (Math.ceil(rect.width * 10) / 10 + 0.3) : 10;
			var h = rect.height ? Math.ceil(rect.height * 10) / 10 : 18;
			widths[String(d)] = w;
			if (h > maxHeight) {
				maxHeight = h;
			}
		}

		probeWrap.removeChild(probe);
		var refInline = document.createElement('span');
		refInline.style.display = 'inline';
		refInline.textContent = '8';

		var testSlot = document.createElement('span');
		testSlot.style.display = 'inline-block';
		testSlot.style.overflow = 'hidden';
		testSlot.style.height = maxHeight + 'px';
		testSlot.style.lineHeight = maxHeight + 'px';
		testSlot.style.verticalAlign = '0px';

		var testInner = document.createElement('span');
		testInner.style.display = 'block';
		testInner.style.height = maxHeight + 'px';
		testInner.style.lineHeight = maxHeight + 'px';
		testInner.textContent = '8';
		testSlot.appendChild(testInner);

		probeWrap.appendChild(refInline);
		probeWrap.appendChild(testSlot);

		var refRect = refInline.getBoundingClientRect();
		var boxRect = testInner.getBoundingClientRect();
		var refCenter = refRect.top + (refRect.height / 2);
		var boxCenter = boxRect.top + (boxRect.height / 2);
		var vAlign = (refRect.height && boxRect.height)
			? (Math.round((boxCenter - refCenter) * 10) / 10)
			: -3;

		hostEl.removeChild(probeWrap);

		var metrics = {
			fontSig: fontSig,
			widths: widths,
			height: maxHeight,
			vAlign: vAlign
		};
		hostEl.__sarahMetrics = metrics;
		return metrics;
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

	/**
	 * Met à jour un compteur avec animation verticale par chiffre et couche
	 * accessible intacte (.sarah-sr-only + aria-hidden="true" sur l'odomètre).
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

		if (prevNum === undefined || prevNum === null) {
			var parsedInitial = parseDigitsFromText($el.text());
			prevNum = (parsedInitial !== null) ? parsedInitial : newNum;
		}

		$el.data('sarahCurrentNum', newNum);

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

		var metrics = measureDigitMetrics(el);
		var stepH = metrics.height;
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

			var slot = document.createElement('span');
			slot.className = 'sarah-odometer-slot';
			slot.style.height = stepH + 'px';
			slot.style.lineHeight = stepH + 'px';
			slot.style.verticalAlign = metrics.vAlign + 'px';

			var fromW = metrics.widths[item.fromChar] || metrics.widths[item.toChar];
			var toW = metrics.widths[item.toChar] || fromW;

			var track = document.createElement('span');
			track.className = 'sarah-odometer-track';

			if (item.fromChar === item.toChar) {
				slot.style.width = toW + 'px';
				var staticDigit = document.createElement('span');
				staticDigit.className = 'sarah-odometer-num';
				staticDigit.style.height = stepH + 'px';
				staticDigit.style.lineHeight = stepH + 'px';
				staticDigit.textContent = item.toChar;
				track.appendChild(staticDigit);
				track.style.transform = 'translateY(0px)';
			} else {
				var seq = buildDigitSequence(item.fromChar, item.toChar, goingUp);
				var steps = seq.length - 1;
				var startOffset = goingUp ? 0 : -(steps * stepH);
				var endOffset = goingUp ? -(steps * stepH) : 0;

				slot.style.width = fromW + 'px';
				track.className = 'sarah-odometer-track is-animating';

				var sIdx;
				for (sIdx = 0; sIdx < seq.length; sIdx++) {
					var digitEl = document.createElement('span');
					digitEl.className = 'sarah-odometer-num';
					digitEl.style.height = stepH + 'px';
					digitEl.style.lineHeight = stepH + 'px';
					digitEl.textContent = seq[sIdx];
					track.appendChild(digitEl);
				}

				track.style.transition = 'none';
				track.style.transform = 'translateY(' + startOffset + 'px)';

				pendingAnimations.push({
					slot: slot,
					track: track,
					toChar: item.toChar,
					toW: toW,
					endOffset: endOffset
				});
			}

			slot.appendChild(track);
			visualSpan.appendChild(slot);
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

			var triggerAnim = function () {
				var pIdx;
				for (pIdx = 0; pIdx < pendingAnimations.length; pIdx++) {
					var anim = pendingAnimations[pIdx];
					anim.track.style.transition = 'transform ' + ANIM_DURATION_MS + 'ms cubic-bezier(0.22, 1, 0.36, 1)';
					anim.track.style.transform = 'translateY(' + anim.endOffset + 'px)';
					anim.slot.style.width = anim.toW + 'px';
				}

				el.__sarahAnimTimer = window.setTimeout(function () {
					var cIdx;
					for (cIdx = 0; cIdx < pendingAnimations.length; cIdx++) {
						var done = pendingAnimations[cIdx];
						if (!done.track.parentNode) {
							continue;
						}
						done.track.className = 'sarah-odometer-track';
						done.track.style.transition = 'none';
						done.track.style.transform = 'translateY(0px)';
						done.track.textContent = '';
						var settled = document.createElement('span');
						settled.className = 'sarah-odometer-num';
						settled.style.height = stepH + 'px';
						settled.style.lineHeight = stepH + 'px';
						settled.textContent = done.toChar;
						done.track.appendChild(settled);
					}
					el.__sarahAnimTimer = null;
				}, ANIM_DURATION_MS + 35);
			};

			if (window.requestAnimationFrame) {
				window.requestAnimationFrame(triggerAnim);
			} else {
				triggerAnim();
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
				lastPositiveDelta: 0,
				baseRate: 0,
				displayRate: 0,
				floatVal: null,
				displayedVal: null,
				allowExtrapolation: allowExtrapolation
			};
		}
		return trackers[key];
	}

	function registerTarget(tracker, $el, prefix, suffix, titleAttr) {
		var i;
		for (i = 0; i < tracker.targets.length; i++) {
			if (tracker.targets[i].el === $el[0]) {
				return;
			}
		}
		var initialParsed = parseDigitsFromText($el.text());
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

		// Premier appel API au chargement : synchronisation immédiate sur la vraie valeur
		if (tracker.lastApiVal === null) {
			tracker.lastApiVal = numVal;
			tracker.lastApiTime = nowMs;
			tracker.lastTickMs = nowMs;
			tracker.floatVal = numVal;
			tracker.baseRate = 0;
			tracker.displayRate = 0;
			renderTrackerValue(tracker, numVal);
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
		if (!tracker.allowExtrapolation || tracker.lastApiVal === null || tracker.displayRate <= 0) {
			tracker.lastTickMs = nowMs;
			return;
		}

		if (nowMs - tracker.lastApiTime > MAX_EXTRAPOLATION_STALE_MS) {
			tracker.lastTickMs = nowMs;
			return;
		}

		var dt = Math.max(0, Math.min(2.0, (nowMs - tracker.lastTickMs) / 1000));
		tracker.lastTickMs = nowMs;
		if (dt <= 0) {
			return;
		}

		tracker.floatVal += tracker.displayRate * dt;
		var nextInt = Math.floor(tracker.floatVal);

		if (nextInt > tracker.displayedVal) {
			renderTrackerValue(tracker, nextInt);
		}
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
		if (hasEye === undefined) {
			var initialText = $.trim(songCtx.$viewsCell.text());
			hasEye = initialText.indexOf('\uD83D\uDC41') === 0 || initialText.indexOf('👁') === 0;
			songCtx.$viewsCell.data('sarahHasEye', hasEye);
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

		var songCtx = inspectSongInfobox($content);
		var needChannel = hasChannelWidgets($content, isMainPage);

		if (!songCtx && !needChannel) {
			return;
		}

		if (window.__sarahLiveStatsTimer) {
			clearInterval(window.__sarahLiveStatsTimer);
			window.__sarahLiveStatsTimer = null;
		}
		if (window.__sarahLiveInterpTimer) {
			clearInterval(window.__sarahLiveInterpTimer);
			window.__sarahLiveInterpTimer = null;
		}

		var trackers = {};
		if (needChannel) {
			collectChannelTrackers($content, trackers, isMainPage);
		}

		var inFlightSong = false;
		var inFlightChannel = false;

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
					inFlightSong = false;
					if (data && data.sarahvideoviews && data.sarahvideoviews.viewCount !== undefined) {
						var songTracker = ensureSongViewsTarget(songCtx, trackers);
						syncTrackerWithApi(songTracker, data.sarahvideoviews.viewCount, Date.now());
					}
				});
				setTimeout(function () {
					inFlightSong = false;
				}, 10000);
			}

			if (needChannel && !inFlightChannel) {
				inFlightChannel = true;
				fetchApiJson({
					action: 'sarahchannelstats'
				}, function (data) {
					inFlightChannel = false;
					if (data && data.sarahchannelstats) {
						var st = data.sarahchannelstats;
						var nowMs = Date.now();
						if (st.viewCount !== undefined && st.viewCount !== null && trackers.channelViews) {
							syncTrackerWithApi(trackers.channelViews, st.viewCount, nowMs);
						}
						if (st.videoCount !== undefined && st.videoCount !== null && trackers.channelVideos) {
							syncTrackerWithApi(trackers.channelVideos, st.videoCount, nowMs);
						}
						if (st.subscriberCount !== undefined && st.subscriberCount !== null && trackers.channelSubs) {
							syncTrackerWithApi(trackers.channelSubs, st.subscriberCount, nowMs);
						}
					}
				});
				setTimeout(function () {
					inFlightChannel = false;
				}, 10000);
			}
		}

		function stepAll() {
			if (document.visibilityState === 'hidden') {
				return;
			}
			var nowMs = Date.now();
			var key;
			for (key in trackers) {
				if (Object.prototype.hasOwnProperty.call(trackers, key)) {
					stepTrackerInterpolation(trackers[key], nowMs);
				}
			}
		}

		// Chargement immédiat dès l'ouverture, appels API toutes les 15 s,
		// et défilement interpolé chaque seconde.
		refreshAll(true);
		window.__sarahLiveStatsTimer = window.setInterval(function () {
			refreshAll(false);
		}, REFRESH_INTERVAL_MS);
		window.__sarahLiveInterpTimer = window.setInterval(stepAll, INTERP_TICK_MS);

		if (window.__sarahVisibilityHandler && document.removeEventListener) {
			document.removeEventListener('visibilitychange', window.__sarahVisibilityHandler);
		}
		if (document.addEventListener) {
			window.__sarahVisibilityHandler = function () {
				if (document.visibilityState !== 'hidden') {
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
				}
			};
			document.addEventListener('visibilitychange', window.__sarahVisibilityHandler);
		}
	}

	mw.hook('wikipage.content').add(function ($content) {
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
        "Interpolation seconde par seconde entre appels API (adaptation hausse/baisse, "
        "non-régression sauf erreur manifeste > 15 %) et animation accessible"
    )

    ok_local = client.local.safe_update_page("MediaWiki:Common.js", _update_js, summary=summary)
    print("Local MediaWiki:Common.js :", ok_local)

    ok_fandom = client.fandom.safe_update_page("MediaWiki:Common.js", _update_js, summary=summary)
    print("Fandom MediaWiki:Common.js :", ok_fandom)

    if not (ok_local and ok_fandom):
        sys.exit(1)


if __name__ == "__main__":
    main()
