<?php
/**
 * api_routes.php — Routes API MediaWiki standard pour sarah-wiki.lfavole.fr
 *
 * Installation sur le serveur MediaWiki (LocalSettings.php) :
 *   require_once "$IP/api_routes.php";
 *
 * Routes exposées :
 *   1. api.php?action=sarahvideoviews&id=<VIDEO_ID>&format=json
 *      Retourne les vues en direct (socialcounts.org) d'une vidéo YouTube active de Sara'h
 *      (y compris les vidéos non répertoriées ; exclut les vidéos supprimées, reuploads et tiers).
 *   2. api.php?action=sarahchannelstats&format=json
 *      Retourne le nombre d'abonnés, le nombre de vues totales et le nombre de vidéos
 *      de la chaîne officielle Sara'h (@SarahOfficiel / UCjt5aCibc8pUxIGn4af8-Jw).
 */

use MediaWiki\Api\ApiBase;
use MediaWiki\MediaWikiServices;
use MediaWiki\Revision\SlotRecord;
use Wikimedia\ParamValidator\ParamValidator;

if ( !defined( 'MEDIAWIKI' ) ) {
	http_response_code( 403 );
	header( 'Content-Type: application/json; charset=utf-8' );
	echo json_encode( [ 'error' => [ 'code' => 'forbidden', 'info' => 'Direct access denied.' ] ] );
	exit;
}

global $wgAPIModules, $wgCrossSiteAJAXdomains, $wgHooks;

$wgAPIModules['sarahvideoviews'] = ApiSarahVideoViews::class;
$wgAPIModules['sarahchannelstats'] = ApiSarahChannelStats::class;

if ( !isset( $wgCrossSiteAJAXdomains ) || !is_array( $wgCrossSiteAJAXdomains ) ) {
	$wgCrossSiteAJAXdomains = [];
}
foreach ( [ 'sarah.fandom.com', 'sarah-wiki.lfavole.fr' ] as $sarahAllowedOrigin ) {
	if ( !in_array( $sarahAllowedOrigin, $wgCrossSiteAJAXdomains, true ) ) {
		$wgCrossSiteAJAXdomains[] = $sarahAllowedOrigin;
	}
}

$wgHooks['MessagesPreLoad'][] = static function ( $title, &$message, $code ) {
	static $helpMessages = [
		'apihelp-sarahvideoviews-summary' => "Retourne le nombre de vues YouTube en direct d'une vidéo active de Sara'h (y compris non répertoriée).",
		'apihelp-sarahvideoviews-param-id' => 'Identifiant de la vidéo YouTube (11 caractères).',
		'apihelp-sarahvideoviews-example-1' => 'Obtenir les vues en direct de Despacito (French Version).',
		'apihelp-sarahchannelstats-summary' => "Retourne le nombre d'abonnés, le nombre de vues totales et le nombre de vidéos de la chaîne YouTube officielle de Sara'h.",
		'apihelp-sarahchannelstats-example-1' => 'Obtenir les statistiques en direct de la chaîne @SarahOfficiel.',
	];
	$parts = explode( '/', (string)$title, 2 );
	$key = strtolower( $parts[0] );
	if ( isset( $helpMessages[$key] ) ) {
		$message = $helpMessages[$key];
		return false;
	}
	return true;
};

/**
 * Fonctions utilitaires internes pour le cache et les requêtes HTTP externes.
 */
final class SarahApiHelper {
	public const SARAH_CHANNEL_ID = 'UCjt5aCibc8pUxIGn4af8-Jw';
	public const SARAH_TOPIC_CHANNEL_ID = 'UCdnnetUfPFOy_5t6FjYnSvw';

	private const ALLOWED_OEMBED_AUTHOR_URLS = [
		'https://www.youtube.com/@sarahofficiel',
		'http://www.youtube.com/@sarahofficiel',
		'https://www.youtube.com/channel/ucjt5acibc8puxign4af8-jw',
		'http://www.youtube.com/channel/ucjt5acibc8puxign4af8-jw',
		'https://www.youtube.com/channel/ucdnnetufpfoy_5t6fjynsvw',
		'http://www.youtube.com/channel/ucdnnetufpfoy_5t6fjynsvw',
		'https://www.youtube.com/user/sarahageali',
		'http://www.youtube.com/user/sarahageali',
		'https://www.youtube.com/@sarahageali',
		'http://www.youtube.com/@sarahageali',
	];

	private static function getCacheDir(): string {
		$dir = rtrim( sys_get_temp_dir(), '/\\' ) . DIRECTORY_SEPARATOR . 'sarah_wiki_api_cache';
		if ( !is_dir( $dir ) ) {
			@mkdir( $dir, 0750, true );
		}
		return $dir;
	}

	/**
	 * Lit une entrée de cache valide (ObjectCache MediaWiki puis repli fichier temp).
	 *
	 * @return mixed|null
	 */
	public static function cacheGet( string $key ) {
		$services = MediaWikiServices::getInstance();
		$hashKey = 'sarahwiki:' . hash( 'sha256', $key );

		if ( method_exists( $services, 'getLocalServerObjectCache' ) ) {
			$val = $services->getLocalServerObjectCache()->get( $hashKey );
			if ( $val !== false && $val !== null ) {
				return $val;
			}
		}

		$file = self::getCacheDir() . DIRECTORY_SEPARATOR . hash( 'sha256', $key ) . '.json';
		if ( is_file( $file ) ) {
			$raw = @file_get_contents( $file );
			if ( is_string( $raw ) && $raw !== '' ) {
				$decoded = json_decode( $raw, true );
				if ( is_array( $decoded ) && isset( $decoded['expires'] ) && (int)$decoded['expires'] > time() ) {
					return $decoded['value'] ?? null;
				}
			}
		}
		return null;
	}

	/**
	 * Écrit une entrée de cache avec TTL en secondes.
	 *
	 * @param mixed $value
	 */
	public static function cacheSet( string $key, $value, int $ttl ): void {
		$services = MediaWikiServices::getInstance();
		$hashKey = 'sarahwiki:' . hash( 'sha256', $key );

		if ( method_exists( $services, 'getLocalServerObjectCache' ) ) {
			$services->getLocalServerObjectCache()->set( $hashKey, $value, $ttl );
		}

		$file = self::getCacheDir() . DIRECTORY_SEPARATOR . hash( 'sha256', $key ) . '.json';
		$payload = json_encode( [
			'expires' => time() + $ttl,
			'value' => $value,
		] );
		if ( is_string( $payload ) ) {
			@file_put_contents( $file, $payload, LOCK_EX );
		}
	}

	/**
	 * Exécute une requête GET HTTP sécurisée vers une URL fixe autorisée.
	 *
	 * @return array{status:int,body:string}
	 */
	public static function httpGet( string $url, int $timeout = 6 ): array {
		$parsed = parse_url( $url );
		$host = strtolower( (string)( $parsed['host'] ?? '' ) );
		if (
			( $parsed['scheme'] ?? '' ) !== 'https' ||
			!in_array( $host, [ 'api.socialcounts.org', 'www.youtube.com' ], true )
		) {
			return [ 'status' => 0, 'body' => '' ];
		}

		$services = MediaWikiServices::getInstance();
		if ( method_exists( $services, 'getHttpRequestFactory' ) ) {
			try {
				$req = $services->getHttpRequestFactory()->create(
					$url,
					[
						'method' => 'GET',
						'timeout' => $timeout,
						'connectTimeout' => 4,
					],
					__METHOD__
				);
				$req->setHeader( 'User-Agent', 'SarahWikiAPI/1.0 (+https://sarah-wiki.lfavole.fr)' );
				$req->setHeader( 'Accept', 'application/json' );
				$req->execute();
				return [
					'status' => (int)$req->getStatus(),
					'body' => (string)$req->getContent(),
				];
			} catch ( \Throwable $e ) {
				// Repli sur cURL si disponible
			}
		}

		if ( function_exists( 'curl_init' ) ) {
			$ch = curl_init( $url );
			if ( $ch !== false ) {
				curl_setopt_array( $ch, [
					CURLOPT_RETURNTRANSFER => true,
					CURLOPT_FOLLOWLOCATION => false,
					CURLOPT_TIMEOUT => $timeout,
					CURLOPT_CONNECTTIMEOUT => 4,
					CURLOPT_HTTPHEADER => [
						'Accept: application/json',
						'User-Agent: SarahWikiAPI/1.0 (+https://sarah-wiki.lfavole.fr)',
					],
				] );
				$body = curl_exec( $ch );
				$status = (int)curl_getinfo( $ch, CURLINFO_HTTP_CODE );
				unset( $ch );
				return [
					'status' => $status,
					'body' => is_string( $body ) ? $body : '',
				];
			}
		}

		return [ 'status' => 0, 'body' => '' ];
	}

	/**
	 * Vérifie si un identifiant vidéo correspond à une vidéo active de Sara'h sur YouTube
	 * (chaîne officielle @SarahOfficiel ou Sara'h - Topic, y compris non répertoriée).
	 *
	 * @return array{allowed:bool,reason:string,httpCode:int,authorName:?string}
	 */
	public static function verifySarahVideo( string $videoId ): array {
		$cacheKey = 'video_allow_' . $videoId;
		$cached = self::cacheGet( $cacheKey );
		if ( is_array( $cached ) && isset( $cached['allowed'] ) ) {
			return $cached;
		}

		$oembedUrl = 'https://www.youtube.com/oembed?url='
			. rawurlencode( 'https://www.youtube.com/watch?v=' . $videoId )
			. '&format=json';
		$resp = self::httpGet( $oembedUrl, 6 );
		$status = $resp['status'];

		if ( $status === 200 ) {
			$data = json_decode( $resp['body'], true );
			$authorUrl = rtrim( strtolower( trim( (string)( $data['author_url'] ?? '' ) ) ), '/' );
			$authorName = isset( $data['author_name'] ) ? (string)$data['author_name'] : null;

			if ( in_array( $authorUrl, self::ALLOWED_OEMBED_AUTHOR_URLS, true ) ) {
				$res = [
					'allowed' => true,
					'reason' => 'ok',
					'httpCode' => 200,
					'authorName' => $authorName,
				];
				self::cacheSet( $cacheKey, $res, 3600 );
				return $res;
			}

			$res = [
				'allowed' => false,
				'reason' => "Cette vidéo n'appartient pas à la chaîne YouTube officielle de Sara'h.",
				'httpCode' => 403,
				'authorName' => $authorName,
			];
			self::cacheSet( $cacheKey, $res, 3600 );
			return $res;
		}

		if ( $status === 400 || $status === 404 ) {
			$res = [
				'allowed' => false,
				'reason' => "Cette vidéo n'est pas ou plus disponible sur YouTube.",
				'httpCode' => 404,
				'authorName' => null,
			];
			self::cacheSet( $cacheKey, $res, 300 );
			return $res;
		}

		// Repli base MediaWiki (ex. intégration désactivée 401/403 ou limitation oEmbed 429/5xx)
		if ( self::isActiveVideoInWikiDb( $videoId ) ) {
			$res = [
				'allowed' => true,
				'reason' => 'wiki_db_verified',
				'httpCode' => 200,
				'authorName' => "Sara'h",
			];
			self::cacheSet( $cacheKey, $res, 1800 );
			return $res;
		}

		return [
			'allowed' => false,
			'reason' => "Impossible de confirmer que cette vidéo appartient à Sara'h sur YouTube.",
			'httpCode' => 403,
			'authorName' => null,
		];
	}

	/**
	 * Vérifie en base MediaWiki si l'ID apparaît comme lien officiel actif dans une Infobox Chanson.
	 */
	private static function isActiveVideoInWikiDb( string $videoId ): bool {
		try {
			$services = MediaWikiServices::getInstance();
			$dbr = method_exists( $services, 'getConnectionProvider' )
				? $services->getConnectionProvider()->getReplicaDatabase()
				: $services->getDBLoadBalancer()->getConnection( DB_REPLICA );

			$qb = $dbr->newSelectQueryBuilder()
				->select( [ 'page_id', 'page_title' ] )
				->from( 'externallinks' )
				->join( 'page', null, 'page_id = el_from' )
				->where( [
					'page_namespace' => NS_MAIN,
					'page_is_redirect' => 0,
				] )
				->andWhere( 'page_title != ' . $dbr->addQuotes( "Liste_des_chansons_de_Sara'h" ) );

			if ( $dbr->fieldExists( 'externallinks', 'el_to_path', __METHOD__ ) ) {
				$qb->andWhere( [
					'el_to_domain_index' => [
						'https://com.youtube.www.',
						'http://com.youtube.www.',
						'https://com.youtube.music.',
						'http://com.youtube.music.',
						'https://com.youtube.',
						'https://be.youtu.',
					],
				] )->andWhere(
					'el_to_path ' . $dbr->buildLike( $dbr->anyString(), $videoId, $dbr->anyString() )
				);
			} elseif ( $dbr->fieldExists( 'externallinks', 'el_to', __METHOD__ ) ) {
				$qb->andWhere(
					'el_to ' . $dbr->buildLike( $dbr->anyString(), $videoId, $dbr->anyString() )
				);
			} else {
				return false;
			}

			$rows = $qb->limit( 10 )->caller( __METHOD__ )->fetchResultSet();
			$revLookup = $services->getRevisionLookup();

			foreach ( $rows as $row ) {
				$rev = $revLookup->getRevisionByPageId( (int)$row->page_id );
				if ( !$rev ) {
					continue;
				}
				$content = $rev->getContent( SlotRecord::MAIN );
				if ( !$content || !method_exists( $content, 'getText' ) ) {
					continue;
				}
				$wt = (string)$content->getText();
				if ( !preg_match( '/\{\{\s*Infobox\s+(?:Chanson|Song)/i', $wt ) ) {
					continue;
				}
				if ( preg_match( '/^\|\s*(?:reupload_link|lien_reupload|archive_link)\s*=.*' . preg_quote( $videoId, '/' ) . '/mi', $wt ) ) {
					return false;
				}
				if ( preg_match( '/^\|\s*(?:youtube_clip|clip_officiel|youtube_link|lien_youtube|lyrics_video|video_paroles)\s*=.*' . preg_quote( $videoId, '/' ) . '/mi', $wt ) ) {
					return true;
				}
				if ( preg_match( '/^\|\s*(?:youtube_music|musique_youtube)\s*=([^\n]+)/mi', $wt, $m ) ) {
					$line = $m[1];
					if ( strpos( $line, $videoId ) !== false && stripos( $line, 'reupload' ) === false && stripos( $line, 'archive' ) === false ) {
						return true;
					}
				}
			}
		} catch ( \Throwable $e ) {
			return false;
		}
		return false;
	}
}

/**
 * Route 1 : api.php?action=sarahvideoviews&id=<VIDEO_ID>
 */
class ApiSarahVideoViews extends ApiBase {
	public function execute(): void {
		$this->getMain()->setCacheMode( 'public' );
		$this->getMain()->setCacheMaxAge( 10 );

		$params = $this->extractRequestParams();
		$videoId = trim( (string)( $params['id'] ?? '' ) );

		if ( !preg_match( '/^[A-Za-z0-9_-]{11}$/', $videoId ) ) {
			$this->dieWithError(
				[ 'rawmessage', 'Identifiant de vidéo YouTube invalide.' ],
				'invalidvideoid',
				[],
				400
			);
		}

		$check = SarahApiHelper::verifySarahVideo( $videoId );
		if ( !$check['allowed'] ) {
			$this->dieWithError(
				[ 'rawmessage', $check['reason'] ],
				$check['httpCode'] === 404 ? 'videonotfound' : 'forbiddenvideo',
				[],
				$check['httpCode']
			);
		}

		$cacheKey = 'sc_video_' . $videoId;
		$payload = SarahApiHelper::cacheGet( $cacheKey );

		if ( !is_array( $payload ) ) {
			$url = 'https://api.socialcounts.org/youtube-video-live-view-count/' . rawurlencode( $videoId );
			$resp = SarahApiHelper::httpGet( $url, 6 );
			if ( $resp['status'] !== 200 || $resp['body'] === '' ) {
				$this->dieWithError(
					[ 'rawmessage', 'Impossible de récupérer le compteur de vues en direct.' ],
					'upstreamerror',
					[],
					502
				);
			}

			$json = json_decode( $resp['body'], true );
			$counters = is_array( $json ) ? ( $json['counters'] ?? null ) : null;
			if ( !is_array( $counters ) ) {
				$this->dieWithError(
					[ 'rawmessage', 'Réponse invalide du service de statistiques.' ],
					'upstreamerror',
					[],
					502
				);
			}

			$est = is_array( $counters['estimation'] ?? null ) ? $counters['estimation'] : [];
			$api = is_array( $counters['api'] ?? null ) ? $counters['api'] : [];

			$viewCount = isset( $est['viewCount'] )
				? (int)$est['viewCount']
				: ( isset( $api['viewCount'] ) ? (int)$api['viewCount'] : null );
			if ( $viewCount === null ) {
				$this->dieWithError(
					[ 'rawmessage', 'Compteur de vues indisponible pour cette vidéo.' ],
					'upstreamerror',
					[],
					502
				);
			}

			$likeCount = isset( $est['likeCount'] )
				? (int)$est['likeCount']
				: ( isset( $api['likeCount'] ) ? (int)$api['likeCount'] : null );
			$commentCount = isset( $est['commentCount'] )
				? (int)$est['commentCount']
				: ( isset( $api['commentCount'] ) ? (int)$api['commentCount'] : null );

			$payload = [
				'videoId' => $videoId,
				'viewCount' => $viewCount,
				'likeCount' => $likeCount,
				'commentCount' => $commentCount,
				'estimation' => $est,
				'api' => $api,
				'source' => 'socialcounts.org',
				'fetchedAt' => gmdate( 'c' ),
			];
			SarahApiHelper::cacheSet( $cacheKey, $payload, 10 );
		}

		$this->getResult()->addValue( null, $this->getModuleName(), $payload );
	}

	public function getAllowedParams(): array {
		return [
			'id' => [
				ParamValidator::PARAM_TYPE => 'string',
				ParamValidator::PARAM_REQUIRED => true,
			],
		];
	}

	protected function getExamplesMessages(): array {
		return [
			'action=sarahvideoviews&id=Nf6UCfL_xCc' => 'apihelp-sarahvideoviews-example-1',
		];
	}

	public function isReadMode(): bool {
		return true;
	}

	public function mustBePosted(): bool {
		return false;
	}
}

/**
 * Route 2 : api.php?action=sarahchannelstats
 */
class ApiSarahChannelStats extends ApiBase {
	public function execute(): void {
		$this->getMain()->setCacheMode( 'public' );
		$this->getMain()->setCacheMaxAge( 10 );

		$cacheKey = 'sc_channel_' . SarahApiHelper::SARAH_CHANNEL_ID;
		$payload = SarahApiHelper::cacheGet( $cacheKey );

		if ( !is_array( $payload ) ) {
			$url = 'https://api.socialcounts.org/youtube-live-subscriber-count/'
				. rawurlencode( SarahApiHelper::SARAH_CHANNEL_ID );
			$resp = SarahApiHelper::httpGet( $url, 6 );
			if ( $resp['status'] !== 200 || $resp['body'] === '' ) {
				$this->dieWithError(
					[ 'rawmessage', 'Impossible de récupérer les statistiques de la chaîne YouTube.' ],
					'upstreamerror',
					[],
					502
				);
			}

			$json = json_decode( $resp['body'], true );
			$counters = is_array( $json ) ? ( $json['counters'] ?? null ) : null;
			if ( !is_array( $counters ) ) {
				$this->dieWithError(
					[ 'rawmessage', 'Réponse invalide du service de statistiques.' ],
					'upstreamerror',
					[],
					502
				);
			}

			$est = is_array( $counters['estimation'] ?? null ) ? $counters['estimation'] : [];
			$api = is_array( $counters['api'] ?? null ) ? $counters['api'] : [];

			$subscriberCount = isset( $est['subscriberCount'] )
				? (int)$est['subscriberCount']
				: ( isset( $api['subscriberCount'] ) ? (int)$api['subscriberCount'] : null );
			$viewCount = isset( $est['viewCount'] )
				? (int)$est['viewCount']
				: ( isset( $api['viewCount'] ) ? (int)$api['viewCount'] : null );
			$videoCount = isset( $est['videoCount'] )
				? (int)$est['videoCount']
				: ( isset( $api['videoCount'] ) ? (int)$api['videoCount'] : null );

			if ( $subscriberCount === null && $viewCount === null && $videoCount === null ) {
				$this->dieWithError(
					[ 'rawmessage', 'Statistiques de la chaîne indisponibles.' ],
					'upstreamerror',
					[],
					502
				);
			}

			$payload = [
				'channelId' => SarahApiHelper::SARAH_CHANNEL_ID,
				'subscriberCount' => $subscriberCount,
				'viewCount' => $viewCount,
				'videoCount' => $videoCount,
				'estimation' => $est,
				'api' => $api,
				'source' => 'socialcounts.org',
				'fetchedAt' => gmdate( 'c' ),
			];
			SarahApiHelper::cacheSet( $cacheKey, $payload, 10 );
		}

		$this->getResult()->addValue( null, $this->getModuleName(), $payload );
	}

	public function getAllowedParams(): array {
		return [];
	}

	protected function getExamplesMessages(): array {
		return [
			'action=sarahchannelstats' => 'apihelp-sarahchannelstats-example-1',
		];
	}

	public function isReadMode(): bool {
		return true;
	}

	public function mustBePosted(): bool {
		return false;
	}
}
