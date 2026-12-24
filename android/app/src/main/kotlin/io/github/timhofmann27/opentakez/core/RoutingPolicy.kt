package io.github.timhofmann27.opentakez.core

import io.github.timhofmann27.opentakez.core.model.Engine
import java.net.URI
import java.net.URISyntaxException

object RoutingPolicy {
    // Same patterns as the gallery-dl providers in backend/app/providers/__init__.py.
    private val tiktokPhoto = Regex("""^/@[^/]+/photo/\d+""")
    private val instagramPost = Regex("""^/(?:[^/]+/)?p/[^/]+/?$""")

    /**
     * Photos need gallery-dl and Spotify links need the matching engine, both only available on
     * the user's server. Without a server this still says DEVICE: the device engine then reports
     * `EngineError.NeedsServer` when resolving.
     */
    fun defaultEngine(url: String, serverConfigured: Boolean): Engine =
        if (serverConfigured && needsServer(url)) Engine.SERVER else Engine.DEVICE

    fun isPhotoLink(url: String): Boolean {
        val path = pathOf(url) ?: return false
        return when {
            Platforms.hostMatches(url, listOf("tiktok.com")) -> tiktokPhoto.containsMatchIn(path)
            Platforms.hostMatches(url, listOf("instagram.com")) -> instagramPost.containsMatchIn(path)
            else -> false
        }
    }

    /** True for links only the server can handle: photo posts and Spotify. */
    fun needsServer(url: String): Boolean = isPhotoLink(url) || isSpotifyLink(url)

    fun isSpotifyLink(url: String): Boolean = Platforms.platformOf(url) == "spotify"

    private fun pathOf(url: String): String? = try {
        URI(url).rawPath
    } catch (_: URISyntaxException) {
        null
    }
}
