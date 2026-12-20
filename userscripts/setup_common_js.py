#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup_common_js.py
Déploie de manière sûre (verrouillage optimiste) le script MediaWiki:Common.js
sur le Wiki local (sarah-wiki.lfavole.fr) et sur Fandom (sarah.fandom.com/fr)
pour actualiser dynamiquement les vues YouTube (chansons + accueil), les vidéos
et les abonnés toutes les 15 secondes (première actualisation à +15 s).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userscripts.client import MediaWikiClient

COMMON_JS_CODE = r"""/* ==========================================================================
   Actualisation dynamique en direct des statistiques YouTube (Sara'h Wiki)
   - Pages de chansons : vues YouTube de la vidéo (action=sarahvideoviews)
   - Page d'accueil    : vues totales, vidéos et abonnés (action=sarahchannelstats)
   - Fréquence         : toutes les 15 s (première actualisation à +15 s)
   ========================================================================== */
(function (mw, $) {
	'use strict';

	var REFRESH_INTERVAL_MS = 15000;
	var LOCAL_HOST = 'sarah-wiki.lfavole.fr';
	var REMOTE_API_URL = 'https://' + LOCAL_HOST + '/api.php';

	function formatNumberFr(num) {
		var n = Math.round(Number(num));
		if (!isFinite(n) || n < 0) {
			return null;
		}
		return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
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

	function applySongViews(songCtx, viewCount) {
		var formatted = formatNumberFr(viewCount);
		if (!formatted) {
			return;
		}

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
			songCtx.$viewsCell = $td;
		}

		var currentText = $.trim(songCtx.$viewsCell.text());
		var hasEye = currentText.indexOf('\uD83D\uDC41') === 0 || currentText.indexOf('👁') === 0;
		songCtx.$viewsCell.text((hasEye ? '👁️ ' : '') + formatted + ' vues');
		songCtx.$viewsCell.attr('title', 'Vues YouTube actualisées en direct (toutes les 15 s)');
	}

	function applyChannelStats($content, stats, isMainPage) {
		var subsFmt = stats.subscriberCount !== undefined && stats.subscriberCount !== null
			? formatNumberFr(stats.subscriberCount)
			: null;
		var viewsFmt = stats.viewCount !== undefined && stats.viewCount !== null
			? formatNumberFr(stats.viewCount)
			: null;
		var videosFmt = stats.videoCount !== undefined && stats.videoCount !== null
			? formatNumberFr(stats.videoCount)
			: null;

		if (viewsFmt) {
			var $viewsBadges = $content.find('.sarah-live-views-badge');
			if ($viewsBadges.length) {
				$viewsBadges.text('👁️ ' + viewsFmt + ' vues YouTube');
			} else if (isMainPage) {
				$content.find('#calendrier-top .accueil-badge-pink').each(function () {
					var txt = $(this).text();
					if (txt.indexOf('vues YouTube') !== -1) {
						$(this).text('👁️ ' + viewsFmt + ' vues YouTube');
					}
				});
			}
			$content.find('.sarah-live-views').text(viewsFmt);
		}

		if (videosFmt) {
			$content.find('.sarah-live-videos-badge').text('🎬 ' + videosFmt + ' vidéos YouTube');
			$content.find('.sarah-live-videos').text(videosFmt);
		}

		if (subsFmt) {
			$content.find('.sarah-live-subs-badge').text('👥 ' + subsFmt + ' abonnés');
			$content.find('.sarah-live-subs').text(subsFmt);
		}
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

		var inFlightSong = false;
		var inFlightChannel = false;

		function refreshAll() {
			if (document.visibilityState === 'hidden') {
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
						applySongViews(songCtx, data.sarahvideoviews.viewCount);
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
						applyChannelStats($content, data.sarahchannelstats, isMainPage);
					}
				});
				setTimeout(function () {
					inFlightChannel = false;
				}, 10000);
			}
		}

		// Première actualisation strictement 15 secondes après le chargement de la page,
		// puis répétition toutes les 15 secondes.
		window.__sarahLiveStatsTimer = window.setInterval(refreshAll, REFRESH_INTERVAL_MS);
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
        "Ajout du script de rafraîchissement YouTube en direct toutes les 15 s "
        "(première actualisation à +15 s)"
    )

    ok_local = client.local.safe_update_page("MediaWiki:Common.js", _update_js, summary=summary)
    print("Local MediaWiki:Common.js :", ok_local)

    ok_fandom = client.fandom.safe_update_page("MediaWiki:Common.js", _update_js, summary=summary)
    print("Fandom MediaWiki:Common.js :", ok_fandom)

    if not (ok_local and ok_fandom):
        sys.exit(1)


if __name__ == "__main__":
    main()
