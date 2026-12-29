package com.saathi.app.ui

import android.view.View

/**
 * All 12 in-app screens navigated inside MainActivity.
 * Screen #7 is the system-level floating assistance overlay managed by HighlightOverlayManager.
 */
enum class SaathiScreen {
    SPLASH,
    ONBOARDING,
    PERMISSIONS,
    CAREGIVER_SETUP,
    HOME,
    SKYLIVE,
    LANGUAGE_VOICE,
    SETTINGS,
    CONNECTIVITY,
    PRIVACY_MODE,
    COMPLETION,
    ERROR,
}

/**
 * Lightweight screen router with deterministic back stack and reduced-motion-aware transitions.
 */
class SaathiScreenRouter(
    private val screenViews: Map<SaathiScreen, View>,
    private val isReducedMotion: () -> Boolean,
    private val onScreenShown: (SaathiScreen) -> Unit = {},
) {
    private val backStack = ArrayDeque<SaathiScreen>()
    var currentScreen: SaathiScreen = SaathiScreen.SPLASH
        private set

    fun showInitial(screen: SaathiScreen) {
        backStack.clear()
        currentScreen = screen
        screenViews.forEach { (key, view) ->
            view.animate().cancel()
            view.alpha = 1f
            view.visibility = if (key == screen) View.VISIBLE else View.GONE
        }
        onScreenShown(screen)
    }

    fun navigateTo(
        screen: SaathiScreen,
        pushBackStack: Boolean = true,
        clearStack: Boolean = false,
    ) {
        if (clearStack) {
            backStack.clear()
        } else if (pushBackStack && currentScreen != screen) {
            backStack.addLast(currentScreen)
        }
        if (currentScreen == screen) {
            screenViews[screen]?.visibility = View.VISIBLE
            onScreenShown(screen)
            return
        }
        val outgoing = screenViews[currentScreen]
        val incoming = screenViews[screen] ?: return
        currentScreen = screen

        screenViews.forEach { (key, view) ->
            if (key != screen && view != outgoing) {
                view.animate().cancel()
                view.visibility = View.GONE
                view.alpha = 1f
            }
        }

        if (isReducedMotion()) {
            outgoing?.animate()?.cancel()
            outgoing?.visibility = View.GONE
            outgoing?.alpha = 1f
            incoming.animate().cancel()
            incoming.alpha = 1f
            incoming.visibility = View.VISIBLE
            onScreenShown(screen)
            return
        }

        outgoing?.animate()?.cancel()
        outgoing?.visibility = View.GONE
        outgoing?.alpha = 1f

        incoming.animate().cancel()
        incoming.alpha = 0f
        incoming.visibility = View.VISIBLE
        incoming.animate()
            .alpha(1f)
            .setDuration(180L)
            .start()
        onScreenShown(screen)
    }

    fun navigateBack(): Boolean {
        val previous = backStack.removeLastOrNull() ?: return false
        navigateTo(previous, pushBackStack = false)
        return true
    }

    fun canGoBack(): Boolean = backStack.isNotEmpty()
}
