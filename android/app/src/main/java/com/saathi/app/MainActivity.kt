package com.saathi.app

import android.Manifest
import android.accessibilityservice.AccessibilityServiceInfo
import android.animation.AnimatorSet
import android.animation.ObjectAnimator
import android.animation.ValueAnimator
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.View
import android.view.accessibility.AccessibilityManager
import android.view.animation.AccelerateDecelerateInterpolator
import android.view.inputmethod.EditorInfo
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.SwitchCompat
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.lifecycleScope
import com.saathi.app.audio.AudioDiagnosticsSnapshot
import com.saathi.app.audio.OnboardingSpeaker
import com.saathi.app.audio.SaathiMicrophoneService
import com.saathi.app.languages.LanguageRegistry
import com.saathi.app.network.SaathiWsClient
import com.saathi.app.protocol.AgentGuidanceMessage
import com.saathi.app.protocol.AgentMode
import com.saathi.app.protocol.ClearHighlightMessage
import com.saathi.app.protocol.ClientKind
import com.saathi.app.protocol.ErrorMessage
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.ExecutionModeMessage
import com.saathi.app.protocol.GoalMessage
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.HintMessage
import com.saathi.app.protocol.InterruptMessage
import com.saathi.app.protocol.InterruptReason
import com.saathi.app.protocol.LanguageMessage
import com.saathi.app.protocol.LanguageSource
import com.saathi.app.protocol.PauseMessage
import com.saathi.app.protocol.PauseReason
import com.saathi.app.protocol.PerformActionMessage
import com.saathi.app.protocol.RepeatMessage
import com.saathi.app.protocol.ResumeMessage
import com.saathi.app.protocol.ServerMessage
import com.saathi.app.protocol.SessionPhase
import com.saathi.app.protocol.SessionReadyMessage
import com.saathi.app.protocol.SessionStateMessage
import com.saathi.app.protocol.SessionStatus
import com.saathi.app.protocol.StartMessage
import com.saathi.app.protocol.StateMessage
import com.saathi.app.protocol.StopMessage
import com.saathi.app.protocol.StoppedMessage
import com.saathi.app.protocol.TaskCompletedMessage
import com.saathi.app.protocol.TaskIntentMessage
import com.saathi.app.protocol.TextInputMessage
import com.saathi.app.protocol.TranscriptMessage
import com.saathi.app.protocol.TranscriptRole
import com.saathi.app.protocol.TypedErrorMessage
import com.saathi.app.protocol.VoiceConfigMessage
import com.saathi.app.session.SaathiSessionState
import com.saathi.app.ui.AccessibilityHelpers
import com.saathi.app.ui.HumanInterventionHelper
import com.saathi.app.ui.LiquidGlassOrbView
import com.saathi.app.ui.SaathiScreen
import com.saathi.app.ui.SaathiScreenRouter
import com.saathi.app.ui.SaathiSliderView
import com.saathi.app.ui.ShimmerSkeletonView
import com.saathi.app.ui.SpeechPace
import com.saathi.app.ui.ThemeMode
import com.saathi.app.ui.UiPreferences
import com.saathi.app.ui.VoiceCatalog
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import java.util.Locale
import java.util.concurrent.atomic.AtomicReference

/**
 * Calm, senior-first entry point hosting all 12 in-app screens (Screen #7 is the
 * system-level Floating Assistance Overlay managed by HighlightOverlayManager)
 * styled in Concept 4: Ambient Voice Stage with pearlescent liquid-glass optics.
 */
class MainActivity : AppCompatActivity() {

    private val mainHandler = Handler(Looper.getMainLooper())
    private lateinit var router: SaathiScreenRouter
    private lateinit var onboardingSpeaker: OnboardingSpeaker
    private lateinit var rootContainer: View

    // Screen 1: Splash
    private lateinit var splashOrb: LiquidGlassOrbView

    // Screen 2: Onboarding
    private var onboardingStep: Int = 0
    private lateinit var onboardingStepIcon: ImageView
    private lateinit var onboardingStepBadge: TextView
    private lateinit var onboardingStepTitle: TextView
    private lateinit var onboardingStepBody: TextView
    private lateinit var onboardingListenButton: Button
    private lateinit var onboardingBackButton: Button
    private lateinit var onboardingNextButton: Button
    private lateinit var onboardingDot1: View
    private lateinit var onboardingDot2: View
    private lateinit var onboardingDot3: View

    // Screen 3: Permissions
    private lateinit var a11yStatusText: TextView
    private lateinit var micStatusText: TextView
    private lateinit var listenA11yButton: Button
    private lateinit var listenMicButton: Button

    // Screen 4: Caregiver Setup
    private lateinit var caregiverLanguageSpinner: Spinner
    private lateinit var caregiverVoiceSpinner: Spinner
    private lateinit var caregiverPaceSlow: Button
    private lateinit var caregiverPaceNormal: Button
    private lateinit var caregiverPaceBrisk: Button
    private lateinit var caregiverPaceSlider: SaathiSliderView
    private lateinit var caregiverPaceValueText: TextView
    private lateinit var caregiverToggleAdvancedButton: Button
    private lateinit var caregiverPinGate: View
    private lateinit var caregiverPinInput: EditText
    private lateinit var caregiverPinErrorText: TextView
    private lateinit var caregiverAdvancedPanel: View
    private lateinit var caregiverTrustedNameInput: EditText
    private lateinit var caregiverTrustedPhoneInput: EditText
    private lateinit var wsUrlInput: EditText
    private lateinit var caregiverSaveFeedback: TextView
    private lateinit var audioDiagnosticsCard: View
    private lateinit var audioDiagnosticsHeader: View
    private lateinit var audioDiagnosticsToggleLabel: TextView
    private lateinit var audioDiagnosticsBody: View
    private lateinit var audioDiagnosticsText: TextView
    private var audioDiagnosticsExpanded = false
    private var caregiverAdvancedUnlocked = false
    private var lastCaregiverLangIndex = -1
    private var lastCaregiverVoiceIndex = -1

    // Screen 5: Home
    private lateinit var homeStatusDot: View
    private lateinit var homeStatusLabel: TextView
    private lateinit var homeReconnectBanner: View
    private lateinit var homeReconnectBannerText: TextView
    private lateinit var homeSetupReminderCard: View
    private lateinit var homeHeroOrb: LiquidGlassOrbView
    private lateinit var homeModeGuideButton: Button
    private lateinit var homeModeAutoButton: Button

    // Screen 6: SkyLive
    private lateinit var liveStageTintView: View
    private lateinit var liveOrbView: LiquidGlassOrbView
    private lateinit var liveStatePill: TextView
    private lateinit var liveModeToggleButton: Button
    private lateinit var liveStateHeadline: TextView
    private lateinit var liveCaptionShimmer: View
    private lateinit var liveShimmerRow1: ShimmerSkeletonView
    private lateinit var liveShimmerRow2: ShimmerSkeletonView
    private lateinit var liveShimmerRow3: ShimmerSkeletonView
    private lateinit var latestHintText: TextView
    private lateinit var liveInlineErrorText: TextView
    private lateinit var pauseButton: Button
    private lateinit var resumeButton: Button
    private lateinit var commandInput: EditText
    private var waitingForFirstCaption = false
    private var lastRenderedTintState: LiquidGlassOrbView.OrbState? = null

    // Screen 8: Language & Voice
    private lateinit var voicePresetsContainer: LinearLayout
    private lateinit var languagesListContainer: LinearLayout

    // Screen 9: Settings
    private lateinit var themeSystemButton: Button
    private lateinit var themeLightButton: Button
    private lateinit var themeDarkButton: Button
    private lateinit var reducedMotionSwitch: SwitchCompat
    private lateinit var settingsPaceSlow: Button
    private lateinit var settingsPaceNormal: Button
    private lateinit var settingsPaceBrisk: Button
    private lateinit var settingsPaceSlider: SaathiSliderView
    private lateinit var settingsPaceValueText: TextView
    private lateinit var settingsModeGuideButton: Button
    private lateinit var settingsModeAutoButton: Button
    private lateinit var settingsLanguageSummary: TextView

    // Screen 10: Connectivity Recovery
    private lateinit var connectivityTitleText: TextView
    private lateinit var connectivityBodyText: TextView

    // Screen 11: Privacy Mode
    private lateinit var privacyModeBodyText: TextView

    // Screen 12: Completion
    private lateinit var completionBodyText: TextView

    // Screen 13: Error & Empty States
    private lateinit var errorTitleText: TextView
    private lateinit var errorBodyText: TextView
    private lateinit var errorRecoveryButton: Button

    private var textFallbackWsClient: SaathiWsClient? = null
    private var lastHintUpdatedAtMs: Long = 0L
    private val pendingPromptAfterConnect = AtomicReference<String?>(null)
    private var splashRunnable: Runnable? = null
    private lateinit var homeBrandLogo: ImageView
    private var homeLogoAnimator: AnimatorSet? = null

    private val micPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        SaathiSessionState.setMicPermissionGranted(granted)
        refreshPermissionBadges()
        if (!granted) {
            SaathiSessionState.setLatestError(getString(R.string.error_mic_denied_fallback))
        } else {
            SaathiSessionState.setLatestError(null)
        }
    }

    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { _ -> }

    override fun onCreate(savedInstanceState: Bundle?) {
        // Apply saved theme before inflating views so DayNight tokens resolve cleanly.
        val savedTheme = UiPreferences.loadThemeMode(this)
        AccessibilityHelpers.applyThemeMode(savedTheme)
        val nightMode = AccessibilityHelpers.toNightMode(savedTheme)
        if (delegate.localNightMode != nightMode) {
            delegate.localNightMode = nightMode
        }
        super.onCreate(savedInstanceState)

        WindowCompat.setDecorFitsSystemWindows(window, false)
        setContentView(R.layout.activity_main)

        onboardingSpeaker = OnboardingSpeaker(this)
        bindViews()
        applyEdgeToEdgeInsets()

        val restoredScreen = savedInstanceState
            ?.getString(KEY_SAVED_SCREEN)
            ?.let { raw -> SaathiScreen.entries.firstOrNull { it.name == raw } }
        onboardingStep = savedInstanceState?.getInt(KEY_SAVED_ONBOARDING_STEP, 0)?.coerceIn(0, 2) ?: 0

        setupRouter(initialScreen = restoredScreen ?: SaathiScreen.SPLASH)
        setupBackNavigation()

        val savedLocale = LanguageRegistry.loadSavedLocale(this)
        val savedVoice = UiPreferences.loadVoiceId(this)
        val savedRate = UiPreferences.loadSpeechRate(this)
        val savedWsUrl = UiPreferences.loadServerWsUrl(this)
        val savedExecMode = UiPreferences.loadExecutionMode(this)
        SaathiSessionState.setLocale(savedLocale)
        SaathiSessionState.setVoiceConfig(savedVoice, savedRate)
        SaathiSessionState.setWsUrl(savedWsUrl)
        SaathiSessionState.setExecutionMode(savedExecMode)
        wsUrlInput.setText(savedWsUrl)

        applyLocaleDirection(savedLocale)
        applyReducedMotionSetting(UiPreferences.loadReducedMotion(this))

        setupSplash(skipTimer = restoredScreen != null && restoredScreen != SaathiScreen.SPLASH)
        setupOnboarding()
        setupPermissions()
        setupCaregiverSetup()
        setupHome()
        setupSkyLive()
        setupLanguageVoiceScreen()
        setupSettingsScreen()
        setupRecoveryAndStateScreens()

        observeSessionState()
        handleDeepLinkIntent(intent)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        if (::router.isInitialized) {
            outState.putString(KEY_SAVED_SCREEN, router.currentScreen.name)
        }
        outState.putInt(KEY_SAVED_ONBOARDING_STEP, onboardingStep)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleDeepLinkIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        AccessibilityHelpers.syncSystemBarAppearance(window, rootContainer)
        ViewCompat.requestApplyInsets(rootContainer)
        refreshPermissionBadges()
        applyReducedMotionSetting(UiPreferences.loadReducedMotion(this))
        if (SaathiSessionState.sessionActive.value &&
            SaathiSessionState.pausedReason.value == null &&
            !SaathiSessionState.privacyRestricted.value
        ) {
            SaathiSessionState.screenRepository.bumpGeneration("foreground_return")
            SaathiSessionState.forceInspectHandler?.invoke()
        }
    }

    override fun onPause() {
        homeLogoAnimator?.cancel()
        homeLogoAnimator = null
        super.onPause()
    }

    override fun onDestroy() {
        homeLogoAnimator?.cancel()
        homeLogoAnimator = null
        splashRunnable?.let { mainHandler.removeCallbacks(it) }
        splashRunnable = null
        onboardingSpeaker.shutdown()
        textFallbackWsClient?.shutdown()
        textFallbackWsClient = null
        super.onDestroy()
    }

    private fun applyEdgeToEdgeInsets() {
        AccessibilityHelpers.syncSystemBarAppearance(window, rootContainer)
        ViewCompat.setOnApplyWindowInsetsListener(rootContainer) { view, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout()
            )
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        rootContainer.post { ViewCompat.requestApplyInsets(rootContainer) }
    }

    private fun bindViews() {
        rootContainer = findViewById(R.id.rootContainer)

        splashOrb = findViewById(R.id.splashOrb)
        homeBrandLogo = findViewById(R.id.homeBrandLogo)

        onboardingStepIcon = findViewById(R.id.onboardingStepIcon)
        onboardingStepBadge = findViewById(R.id.onboardingStepBadge)
        onboardingStepTitle = findViewById(R.id.onboardingStepTitle)
        onboardingStepBody = findViewById(R.id.onboardingStepBody)
        onboardingListenButton = findViewById(R.id.onboardingListenButton)
        onboardingBackButton = findViewById(R.id.onboardingBackButton)
        onboardingNextButton = findViewById(R.id.onboardingNextButton)
        onboardingDot1 = findViewById(R.id.onboardingDot1)
        onboardingDot2 = findViewById(R.id.onboardingDot2)
        onboardingDot3 = findViewById(R.id.onboardingDot3)

        a11yStatusText = findViewById(R.id.a11yStatusText)
        micStatusText = findViewById(R.id.micStatusText)
        listenA11yButton = findViewById(R.id.listenA11yButton)
        listenMicButton = findViewById(R.id.listenMicButton)

        caregiverLanguageSpinner = findViewById(R.id.caregiverLanguageSpinner)
        caregiverVoiceSpinner = findViewById(R.id.caregiverVoiceSpinner)
        caregiverPaceSlow = findViewById(R.id.caregiverPaceSlow)
        caregiverPaceNormal = findViewById(R.id.caregiverPaceNormal)
        caregiverPaceBrisk = findViewById(R.id.caregiverPaceBrisk)
        caregiverPaceSlider = findViewById(R.id.caregiverPaceSlider)
        caregiverPaceValueText = findViewById(R.id.caregiverPaceValueText)
        caregiverToggleAdvancedButton = findViewById(R.id.caregiverToggleAdvancedButton)
        caregiverPinGate = findViewById(R.id.caregiverPinGate)
        caregiverPinInput = findViewById(R.id.caregiverPinInput)
        caregiverPinErrorText = findViewById(R.id.caregiverPinErrorText)
        caregiverAdvancedPanel = findViewById(R.id.caregiverAdvancedPanel)
        caregiverTrustedNameInput = findViewById(R.id.caregiverTrustedNameInput)
        caregiverTrustedPhoneInput = findViewById(R.id.caregiverTrustedPhoneInput)
        wsUrlInput = findViewById(R.id.wsUrlInput)
        caregiverSaveFeedback = findViewById(R.id.caregiverSaveFeedback)
        audioDiagnosticsCard = findViewById(R.id.audioDiagnosticsCard)
        audioDiagnosticsHeader = findViewById(R.id.audioDiagnosticsHeader)
        audioDiagnosticsToggleLabel = findViewById(R.id.audioDiagnosticsToggleLabel)
        audioDiagnosticsBody = findViewById(R.id.audioDiagnosticsBody)
        audioDiagnosticsText = findViewById(R.id.audioDiagnosticsText)

        homeStatusDot = findViewById(R.id.homeStatusDot)
        homeStatusLabel = findViewById(R.id.homeStatusLabel)
        homeReconnectBanner = findViewById(R.id.homeReconnectBanner)
        homeReconnectBannerText = findViewById(R.id.homeReconnectBannerText)
        homeSetupReminderCard = findViewById(R.id.homeSetupReminderCard)
        homeHeroOrb = findViewById(R.id.homeHeroOrb)
        homeModeGuideButton = findViewById(R.id.homeModeGuideButton)
        homeModeAutoButton = findViewById(R.id.homeModeAutoButton)

        liveStageTintView = findViewById(R.id.liveStageTintView)
        liveOrbView = findViewById(R.id.liveOrbView)
        liveStatePill = findViewById(R.id.liveStatePill)
        liveModeToggleButton = findViewById(R.id.liveModeToggleButton)
        liveStateHeadline = findViewById(R.id.liveStateHeadline)
        liveCaptionShimmer = findViewById(R.id.liveCaptionShimmer)
        liveShimmerRow1 = findViewById(R.id.liveShimmerRow1)
        liveShimmerRow2 = findViewById(R.id.liveShimmerRow2)
        liveShimmerRow3 = findViewById(R.id.liveShimmerRow3)
        latestHintText = findViewById(R.id.latestHintText)
        liveInlineErrorText = findViewById(R.id.liveInlineErrorText)
        pauseButton = findViewById(R.id.pauseButton)
        resumeButton = findViewById(R.id.resumeButton)
        commandInput = findViewById(R.id.commandInput)

        voicePresetsContainer = findViewById(R.id.voicePresetsContainer)
        languagesListContainer = findViewById(R.id.languagesListContainer)

        themeSystemButton = findViewById(R.id.themeSystemButton)
        themeLightButton = findViewById(R.id.themeLightButton)
        themeDarkButton = findViewById(R.id.themeDarkButton)
        reducedMotionSwitch = findViewById(R.id.reducedMotionSwitch)
        settingsPaceSlow = findViewById(R.id.settingsPaceSlow)
        settingsPaceNormal = findViewById(R.id.settingsPaceNormal)
        settingsPaceBrisk = findViewById(R.id.settingsPaceBrisk)
        settingsPaceSlider = findViewById(R.id.settingsPaceSlider)
        settingsPaceValueText = findViewById(R.id.settingsPaceValueText)
        settingsModeGuideButton = findViewById(R.id.settingsModeGuideButton)
        settingsModeAutoButton = findViewById(R.id.settingsModeAutoButton)
        settingsLanguageSummary = findViewById(R.id.settingsLanguageSummary)

        connectivityTitleText = findViewById(R.id.connectivityTitleText)
        connectivityBodyText = findViewById(R.id.connectivityBodyText)
        privacyModeBodyText = findViewById(R.id.privacyModeBodyText)
        completionBodyText = findViewById(R.id.completionBodyText)
        errorTitleText = findViewById(R.id.errorTitleText)
        errorBodyText = findViewById(R.id.errorBodyText)
        errorRecoveryButton = findViewById(R.id.errorRecoveryButton)
    }

    private fun setupRouter(initialScreen: SaathiScreen) {
        router = SaathiScreenRouter(
            screenViews = mapOf(
                SaathiScreen.SPLASH to findViewById(R.id.screenSplash),
                SaathiScreen.ONBOARDING to findViewById(R.id.screenOnboarding),
                SaathiScreen.PERMISSIONS to findViewById(R.id.screenPermissions),
                SaathiScreen.CAREGIVER_SETUP to findViewById(R.id.screenCaregiverSetup),
                SaathiScreen.HOME to findViewById(R.id.screenHome),
                SaathiScreen.SKYLIVE to findViewById(R.id.screenSkyLive),
                SaathiScreen.LANGUAGE_VOICE to findViewById(R.id.screenLanguageVoice),
                SaathiScreen.SETTINGS to findViewById(R.id.screenSettings),
                SaathiScreen.CONNECTIVITY to findViewById(R.id.screenConnectivity),
                SaathiScreen.PRIVACY_MODE to findViewById(R.id.screenPrivacy),
                SaathiScreen.COMPLETION to findViewById(R.id.screenCompletion),
                SaathiScreen.ERROR to findViewById(R.id.screenError),
            ),
            isReducedMotion = {
                AccessibilityHelpers.isReducedMotionEnabled(this, UiPreferences.loadReducedMotion(this))
            },
            onScreenShown = { screen ->
                onboardingSpeaker.stop()
                if (screen == SaathiScreen.PERMISSIONS) refreshPermissionBadges()
                if (screen == SaathiScreen.LANGUAGE_VOICE) renderLanguageAndVoiceLists()
                if (screen == SaathiScreen.SETTINGS) refreshSettingsUi()
                if (screen == SaathiScreen.CAREGIVER_SETUP) refreshCaregiverPaceButtons()
                val announceText = when (screen) {
                    SaathiScreen.HOME -> getString(R.string.home_headline)
                    SaathiScreen.ONBOARDING -> onboardingStepTitle.text
                    SaathiScreen.PERMISSIONS -> getString(R.string.permissions_title)
                    SaathiScreen.CAREGIVER_SETUP -> getString(R.string.caregiver_title)
                    SaathiScreen.LANGUAGE_VOICE -> getString(R.string.lang_voice_title)
                    SaathiScreen.SETTINGS -> getString(R.string.settings_title)
                    SaathiScreen.CONNECTIVITY -> getString(R.string.connectivity_title)
                    SaathiScreen.PRIVACY_MODE -> getString(R.string.privacy_mode_title)
                    SaathiScreen.COMPLETION -> getString(R.string.completion_title)
                    SaathiScreen.ERROR -> errorTitleText.text
                    else -> null
                }
                AccessibilityHelpers.announce(rootContainer, announceText)
            },
        )
        router.showInitial(initialScreen)
    }

    private fun setupBackNavigation() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (router.currentScreen == SaathiScreen.ONBOARDING && onboardingStep > 0) {
                    onboardingStep -= 1
                    renderOnboardingStep()
                    return
                }
                if (router.navigateBack()) return
                isEnabled = false
                onBackPressedDispatcher.onBackPressed()
                isEnabled = true
            }
        })
    }

    private fun handleDeepLinkIntent(intent: Intent?) {
        when (intent?.getStringExtra(EXTRA_OPEN_SCREEN)) {
            SCREEN_ARG_PRIVACY -> {
                splashRunnable?.let { mainHandler.removeCallbacks(it) }
                router.navigateTo(SaathiScreen.PRIVACY_MODE, pushBackStack = false)
            }
            SCREEN_ARG_HUMAN_HELP -> {
                splashRunnable?.let { mainHandler.removeCallbacks(it) }
                showHumanInterventionDialog()
            }
        }
    }

    private fun showHumanInterventionDialog() {
        SaathiSessionState.cancelPendingActionsHandler?.invoke("human_help_requested")
        if (SaathiSessionState.executionMode.value == ExecutionMode.AUTO) {
            SaathiSessionState.autoInterruptHandoffHandler?.invoke()
        }
        val trustedName = UiPreferences.loadTrustedPersonName(this)
        val trustedPhone = UiPreferences.loadTrustedPersonPhone(this)
        val appLabel = SaathiSessionState.screenRepository.latestSnapshot.value
            ?.observation?.appLabel
        val summaryText = HumanInterventionHelper.buildPrivacySafeSummary(
            goal = SaathiSessionState.activeTaskIntent.value,
            appLabel = appLabel,
            lastStep = SaathiSessionState.latestGuidance.value?.recommendedAction,
        )

        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val pad = dp(20)
            setPadding(pad, dp(12), pad, dp(8))
        }
        val descView = TextView(this).apply {
            text = if (trustedName.isNotBlank()) {
                "${getString(R.string.human_help_desc)} ($trustedName)"
            } else {
                getString(R.string.human_help_desc)
            }
            setTextAppearance(R.style.TextAppearance_Saathi_BodyMedium)
        }
        val labelView = TextView(this).apply {
            text = getString(R.string.human_help_summary_label)
            setTextAppearance(R.style.TextAppearance_Saathi_LabelLarge)
            setPadding(0, dp(12), 0, dp(4))
        }
        val summaryInput = EditText(this).apply {
            setText(summaryText)
            setBackgroundResource(R.drawable.bg_input_rounded)
            minHeight = dp(96)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            setTextColor(ContextCompat.getColor(context, R.color.token_ink_primary))
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
        }
        container.addView(descView)
        container.addView(labelView)
        container.addView(summaryInput)

        val dialog = androidx.appcompat.app.AlertDialog.Builder(this)
            .setTitle(R.string.human_help_title)
            .setView(container)
            .setPositiveButton(R.string.human_help_call) { _, _ ->
                try {
                    startActivity(HumanInterventionHelper.buildDialIntent(trustedPhone))
                } catch (_: android.content.ActivityNotFoundException) {
                    SaathiSessionState.setLatestError(getString(R.string.human_help_no_app))
                }
            }
            .setNeutralButton(R.string.human_help_message) { _, _ ->
                val body = summaryInput.text?.toString().orEmpty()
                try {
                    startActivity(HumanInterventionHelper.buildSmsIntent(trustedPhone, body))
                } catch (_: android.content.ActivityNotFoundException) {
                    SaathiSessionState.setLatestError(getString(R.string.human_help_no_app))
                }
            }
            .setNegativeButton(R.string.human_help_continue) { d, _ ->
                d.dismiss()
            }
            .create()
        dialog.setOnDismissListener {
            SaathiSessionState.screenRepository.bumpGeneration("human_help_dismissed")
            if (SaathiSessionState.sessionActive.value &&
                SaathiSessionState.pausedReason.value == null &&
                !SaathiSessionState.privacyRestricted.value
            ) {
                SaathiSessionState.forceInspectHandler?.invoke()
            }
        }
        dialog.show()
    }

    // Screen 1: Splash (bounded 850ms transition — skipped when restoring from theme change)
    private fun setupSplash(skipTimer: Boolean) {
        splashOrb.setState(LiquidGlassOrbView.OrbState.IDLE)
        if (skipTimer) return
        val task = Runnable {
            if (isFinishing || isDestroyed) return@Runnable
            if (router.currentScreen != SaathiScreen.SPLASH) return@Runnable
            val target = if (UiPreferences.isOnboardingCompleted(this)) {
                SaathiScreen.HOME
            } else {
                SaathiScreen.ONBOARDING
            }
            router.navigateTo(target, clearStack = true)
        }
        splashRunnable = task
        mainHandler.postDelayed(task, SPLASH_DURATION_MS)
    }

    // Screen 2: First-Time Onboarding (3-step wizard with Listen Aloud)
    private fun setupOnboarding() {
        renderOnboardingStep()

        findViewById<Button>(R.id.onboardingSkipButton).setOnClickListener {
            UiPreferences.setOnboardingCompleted(this, true)
            router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }
        onboardingBackButton.setOnClickListener {
            if (onboardingStep > 0) {
                onboardingStep -= 1
                renderOnboardingStep()
            }
        }
        onboardingNextButton.setOnClickListener {
            if (onboardingStep < 2) {
                onboardingStep += 1
                renderOnboardingStep()
            } else {
                UiPreferences.setOnboardingCompleted(this, true)
                router.navigateTo(SaathiScreen.PERMISSIONS, clearStack = true)
            }
        }
        onboardingListenButton.setOnClickListener {
            val speech = "${onboardingStepTitle.text}. ${onboardingStepBody.text}"
            onboardingSpeaker.toggleSpeak(KEY_LISTEN_ONBOARDING, speech, SaathiSessionState.locale.value)
        }
    }

    private fun renderOnboardingStep() {
        val (iconRes, badgeRes, titleRes, bodyRes) = when (onboardingStep) {
            0 -> OnboardingStep(
                R.drawable.ic_mic,
                R.string.onboarding_step_1_badge,
                R.string.onboarding_step_1_title,
                R.string.onboarding_step_1_body,
            )
            1 -> OnboardingStep(
                R.drawable.ic_check_circle,
                R.string.onboarding_step_2_badge,
                R.string.onboarding_step_2_title,
                R.string.onboarding_step_2_body,
            )
            else -> OnboardingStep(
                R.drawable.ic_shield,
                R.string.onboarding_step_3_badge,
                R.string.onboarding_step_3_title,
                R.string.onboarding_step_3_body,
            )
        }
        onboardingStepIcon.setImageResource(iconRes)
        onboardingStepBadge.setText(badgeRes)
        onboardingStepTitle.setText(titleRes)
        onboardingStepBody.setText(bodyRes)
        onboardingBackButton.visibility = if (onboardingStep == 0) View.INVISIBLE else View.VISIBLE
        onboardingNextButton.setText(
            if (onboardingStep == 2) R.string.onboarding_get_started else R.string.action_next
        )

        val dots = listOf(onboardingDot1, onboardingDot2, onboardingDot3)
        dots.forEachIndexed { idx, dot ->
            val active = idx == onboardingStep
            dot.setBackgroundResource(
                if (active) R.drawable.bg_step_dot_active else R.drawable.bg_step_dot_inactive
            )
            val lp = dot.layoutParams
            lp.width = dp(if (active) 28 else 10)
            dot.layoutParams = lp
        }
    }

    // Screen 3: Permission Education
    private fun setupPermissions() {
        findViewById<ImageButton>(R.id.permissionsBackButton).setOnClickListener {
            if (!router.navigateBack()) router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }
        listenA11yButton.setOnClickListener {
            val speech = "${getString(R.string.perm_a11y_title)}. ${getString(R.string.perm_a11y_body)}"
            onboardingSpeaker.toggleSpeak(KEY_LISTEN_A11Y, speech, SaathiSessionState.locale.value)
        }
        listenMicButton.setOnClickListener {
            val speech = "${getString(R.string.perm_mic_title)}. ${getString(R.string.perm_mic_body)}"
            onboardingSpeaker.toggleSpeak(KEY_LISTEN_MIC, speech, SaathiSessionState.locale.value)
        }
        findViewById<Button>(R.id.openA11yButton).setOnClickListener {
            onboardingSpeaker.stop()
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }
        findViewById<Button>(R.id.grantMicButton).setOnClickListener {
            onboardingSpeaker.stop()
            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
        findViewById<Button>(R.id.permissionsContinueButton).setOnClickListener {
            router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }
    }

    // Screen 4: Caregiver Setup (protected Advanced Connection section)
    private fun setupCaregiverSetup() {
        findViewById<ImageButton>(R.id.caregiverBackButton).setOnClickListener {
            if (!router.navigateBack()) router.navigateTo(SaathiScreen.SETTINGS)
        }

        val entries = LanguageRegistry.supported
        caregiverLanguageSpinner.adapter = ArrayAdapter(
            this,
            R.layout.item_saathi_spinner,
            entries.map { "${it.nativeName} (${it.englishName})" },
        ).apply {
            setDropDownViewResource(R.layout.item_saathi_spinner_dropdown)
        }
        val initialLangIdx = entries.indexOfFirst { it.locale == SaathiSessionState.locale.value }.coerceAtLeast(0)
        lastCaregiverLangIndex = initialLangIdx
        caregiverLanguageSpinner.setSelection(initialLangIdx, false)
        caregiverLanguageSpinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (position == lastCaregiverLangIndex) return
                lastCaregiverLangIndex = position
                selectLanguage(entries[position].locale)
            }
            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
        }

        val voicePresets = VoiceCatalog.presets
        caregiverVoiceSpinner.adapter = ArrayAdapter(
            this,
            R.layout.item_saathi_spinner,
            voicePresets.map { "${getString(it.nameRes)} — ${getString(it.descRes)}" },
        ).apply {
            setDropDownViewResource(R.layout.item_saathi_spinner_dropdown)
        }
        val initialVoiceIdx = voicePresets.indexOfFirst { it.id == UiPreferences.loadVoiceId(this) }.coerceAtLeast(0)
        lastCaregiverVoiceIndex = initialVoiceIdx
        caregiverVoiceSpinner.setSelection(initialVoiceIdx, false)
        caregiverVoiceSpinner.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (position == lastCaregiverVoiceIndex) return
                lastCaregiverVoiceIndex = position
                selectVoice(voicePresets[position].id)
            }
            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
        }

        findViewById<Button>(R.id.caregiverPreviewVoiceButton).setOnClickListener {
            previewSelectedVoice(UiPreferences.loadVoiceId(this))
        }

        caregiverPaceSlow.setOnClickListener { setSpeechPace(SpeechPace.SLOW) }
        caregiverPaceNormal.setOnClickListener { setSpeechPace(SpeechPace.NORMAL) }
        caregiverPaceBrisk.setOnClickListener { setSpeechPace(SpeechPace.BRISK) }
        setupPaceSlider(caregiverPaceSlider)

        caregiverTrustedNameInput.setText(UiPreferences.loadTrustedPersonName(this))
        caregiverTrustedPhoneInput.setText(UiPreferences.loadTrustedPersonPhone(this))
        val saveTrustedPerson = {
            UiPreferences.saveTrustedPersonName(this, caregiverTrustedNameInput.text?.toString().orEmpty())
            UiPreferences.saveTrustedPersonPhone(this, caregiverTrustedPhoneInput.text?.toString().orEmpty())
        }
        caregiverTrustedNameInput.setOnFocusChangeListener { _, hasFocus -> if (!hasFocus) saveTrustedPerson() }
        caregiverTrustedPhoneInput.setOnFocusChangeListener { _, hasFocus -> if (!hasFocus) saveTrustedPerson() }

        caregiverToggleAdvancedButton.setOnClickListener {
            if (caregiverAdvancedUnlocked) {
                caregiverAdvancedUnlocked = false
                caregiverAdvancedPanel.visibility = View.GONE
                caregiverPinGate.visibility = View.GONE
                caregiverToggleAdvancedButton.setText(R.string.caregiver_unlock_btn)
            } else {
                caregiverPinErrorText.visibility = View.GONE
                caregiverPinInput.setText("")
                caregiverPinGate.visibility = View.VISIBLE
            }
        }

        findViewById<Button>(R.id.caregiverPinConfirmButton).setOnClickListener {
            val entered = caregiverPinInput.text?.toString()?.trim().orEmpty()
            val pinEnabled = UiPreferences.isCaregiverPinEnabled(this)
            val unlocked = when {
                !pinEnabled && entered.isEmpty() -> true
                !pinEnabled && entered.length == 4 && entered.all(Char::isDigit) ->
                    UiPreferences.setCaregiverPin(this, entered)
                pinEnabled -> UiPreferences.verifyCaregiverPin(this, entered)
                else -> false
            }
            if (unlocked) {
                caregiverPinErrorText.visibility = View.GONE
                caregiverPinGate.visibility = View.GONE
                caregiverAdvancedUnlocked = true
                wsUrlInput.setText(UiPreferences.loadServerWsUrl(this))
                caregiverAdvancedPanel.visibility = View.VISIBLE
                caregiverToggleAdvancedButton.setText(R.string.caregiver_lock_btn)
            } else {
                caregiverPinErrorText.visibility = View.VISIBLE
            }
        }

        findViewById<Button>(R.id.caregiverSaveConnectionButton).setOnClickListener {
            val url = wsUrlInput.text?.toString()?.trim().orEmpty()
            if (!url.startsWith("ws://") && !url.startsWith("wss://")) {
                caregiverSaveFeedback.setTextColor(ContextCompat.getColor(this, R.color.token_error))
                caregiverSaveFeedback.setText(R.string.error_invalid_ws_url)
                caregiverSaveFeedback.visibility = View.VISIBLE
                return@setOnClickListener
            }
            UiPreferences.saveServerWsUrl(this, url)
            SaathiSessionState.setWsUrl(url)
            caregiverSaveFeedback.setTextColor(ContextCompat.getColor(this, R.color.token_success))
            caregiverSaveFeedback.setText(R.string.caregiver_connection_saved)
            caregiverSaveFeedback.visibility = View.VISIBLE
        }

        findViewById<Button>(R.id.caregiverDoneButton).setOnClickListener {
            UiPreferences.saveTrustedPersonName(this, caregiverTrustedNameInput.text?.toString().orEmpty())
            UiPreferences.saveTrustedPersonPhone(this, caregiverTrustedPhoneInput.text?.toString().orEmpty())
            if (!router.navigateBack()) router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }

        if (BuildConfig.DEBUG) {
            audioDiagnosticsCard.visibility = View.VISIBLE
            audioDiagnosticsBody.visibility = if (audioDiagnosticsExpanded) View.VISIBLE else View.GONE
            audioDiagnosticsToggleLabel.text = if (audioDiagnosticsExpanded) "Hide" else "Show"
            audioDiagnosticsText.text = formatAudioDiagnostics(SaathiSessionState.audioDiagnostics.value)
            audioDiagnosticsHeader.setOnClickListener {
                audioDiagnosticsExpanded = !audioDiagnosticsExpanded
                audioDiagnosticsBody.visibility = if (audioDiagnosticsExpanded) View.VISIBLE else View.GONE
                audioDiagnosticsToggleLabel.text = if (audioDiagnosticsExpanded) "Hide" else "Show"
            }
        } else {
            audioDiagnosticsCard.visibility = View.GONE
        }
    }

    // Screen 5: Home Screen
    private fun setupHome() {
        homeHeroOrb.setState(LiquidGlassOrbView.OrbState.IDLE)

        findViewById<ImageButton>(R.id.homeLanguageButton).setOnClickListener {
            router.navigateTo(SaathiScreen.LANGUAGE_VOICE)
        }
        findViewById<ImageButton>(R.id.homeSettingsButton).setOnClickListener {
            router.navigateTo(SaathiScreen.SETTINGS)
        }
        homeSetupReminderCard.setOnClickListener {
            router.navigateTo(SaathiScreen.PERMISSIONS)
        }
        homeReconnectBanner.setOnClickListener {
            router.navigateTo(SaathiScreen.CONNECTIVITY)
        }

        val startListener = View.OnClickListener {
            if (SaathiSessionState.sessionActive.value &&
                SaathiSessionState.status.value != SessionStatus.DISCONNECTED
            ) {
                if (SaathiSessionState.pausedReason.value != null) {
                    resumeSession()
                }
            } else {
                startGuidanceSession()
            }
            router.navigateTo(SaathiScreen.SKYLIVE)
        }
        homeHeroOrb.setOnClickListener(startListener)
        findViewById<Button>(R.id.homeStartButton).setOnClickListener(startListener)

        homeModeGuideButton.setOnClickListener { selectExecutionMode(ExecutionMode.GUIDE) }
        homeModeAutoButton.setOnClickListener { selectExecutionMode(ExecutionMode.AUTO) }
        refreshExecutionModeUi()

        findViewById<View>(R.id.chipBluetooth).setOnClickListener {
            startWithExamplePrompt(getString(R.string.chip_bluetooth))
        }
        findViewById<View>(R.id.chipTextSize).setOnClickListener {
            startWithExamplePrompt(getString(R.string.chip_text_size))
        }
        findViewById<View>(R.id.chipMorningAlarm).setOnClickListener {
            startWithExamplePrompt(getString(R.string.chip_morning_alarm))
        }
        findViewById<View>(R.id.chipFindPhoto).setOnClickListener {
            startWithExamplePrompt(getString(R.string.chip_find_photo))
        }
        findViewById<Button>(R.id.homeTypeInsteadButton).setOnClickListener {
            router.navigateTo(SaathiScreen.SKYLIVE)
            commandInput.requestFocus()
        }
        findViewById<TextView>(R.id.homeVersionText).text =
            "v${BuildConfig.VERSION_NAME} (build ${BuildConfig.VERSION_CODE})"
    }

    private fun startWithExamplePrompt(prompt: String) {
        val text = prompt.trim().take(400)
        if (text.isEmpty()) return
        latestHintText.text = text
        waitingForFirstCaption = false
        if (!SaathiSessionState.sessionActive.value) {
            pendingPromptAfterConnect.set(text)
            startGuidanceSession()
        } else {
            pendingPromptAfterConnect.set(null)
            sendTextCommand(text)
        }
        router.navigateTo(SaathiScreen.SKYLIVE)
    }

    // Screen 6: SkyLive Assistant Screen
    private fun setupSkyLive() {
        liveShimmerRow1.setCornerRadiusDp(9f)
        liveShimmerRow2.setCornerRadiusDp(9f)
        liveShimmerRow3.setCornerRadiusDp(7f)

        findViewById<ImageButton>(R.id.liveBackButton).setOnClickListener {
            router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }
        liveModeToggleButton.setOnClickListener {
            val next = if (SaathiSessionState.executionMode.value == ExecutionMode.AUTO) {
                ExecutionMode.GUIDE
            } else {
                ExecutionMode.AUTO
            }
            selectExecutionMode(next)
        }
        findViewById<ImageButton>(R.id.livePrivacyButton).setOnClickListener {
            if (SaathiSessionState.sessionActive.value) {
                SaathiSessionState.setPaused(PauseReason.USER_PAUSE)
                SaathiSessionState.send(PauseMessage(PauseReason.USER_PAUSE))
            }
            router.navigateTo(SaathiScreen.PRIVACY_MODE)
        }
        liveOrbView.setOnClickListener {
            if (!SaathiSessionState.sessionActive.value) {
                startGuidanceSession()
            } else if (SaathiSessionState.pausedReason.value != null) {
                resumeSession()
            }
        }
        pauseButton.setOnClickListener {
            if (!SaathiSessionState.sessionActive.value) return@setOnClickListener
            if (textFallbackWsClient != null) {
                SaathiSessionState.setPaused(PauseReason.USER_PAUSE)
                SaathiSessionState.send(PauseMessage(PauseReason.USER_PAUSE))
            } else {
                val intent = Intent(this, SaathiMicrophoneService::class.java)
                    .setAction(SaathiMicrophoneService.ACTION_PAUSE)
                startService(intent)
            }
        }
        resumeButton.setOnClickListener {
            resumeSession()
        }
        findViewById<Button>(R.id.repeatButton).setOnClickListener {
            if (SaathiSessionState.sessionActive.value) {
                SaathiSessionState.send(
                    RepeatMessage(
                        screenRev = SaathiSessionState.screenRev.get(),
                        goalRev = SaathiSessionState.goalRev.get(),
                        guidanceRev = SaathiSessionState.guidanceRev.get(),
                    )
                )
            }
        }
        findViewById<Button>(R.id.stopButton).setOnClickListener {
            stopGuidanceSession()
            router.navigateTo(SaathiScreen.COMPLETION, pushBackStack = false)
        }
        findViewById<ImageButton>(R.id.sendCommandButton).setOnClickListener {
            sendTextCommand(commandInput.text?.toString().orEmpty())
            commandInput.setText("")
        }
        commandInput.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEND) {
                sendTextCommand(commandInput.text?.toString().orEmpty())
                commandInput.setText("")
                true
            } else {
                false
            }
        }
    }

    // Screen 8: Language & Voice Selection (all 15 locales + voice presets with live Preview)
    private fun setupLanguageVoiceScreen() {
        findViewById<ImageButton>(R.id.langBackButton).setOnClickListener {
            if (!router.navigateBack()) router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }
        renderLanguageAndVoiceLists()
    }

    private fun renderLanguageAndVoiceLists() {
        val currentVoiceId = UiPreferences.loadVoiceId(this)
        val currentLocale = SaathiSessionState.locale.value

        voicePresetsContainer.removeAllViews()
        VoiceCatalog.presets.forEach { preset ->
            val selected = preset.id == currentVoiceId
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = android.view.Gravity.CENTER_VERTICAL
                setBackgroundResource(
                    if (selected) R.drawable.bg_list_row_selected else R.drawable.bg_glass_pill
                )
                setPadding(dp(16), dp(12), dp(12), dp(12))
                minimumHeight = dp(60)
                isClickable = true
                isFocusable = true
                setOnClickListener {
                    selectVoice(preset.id)
                    renderLanguageAndVoiceLists()
                }
            }
            val textCol = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
            }
            textCol.addView(TextView(this).apply {
                text = getString(preset.nameRes)
                setTextAppearance(R.style.TextAppearance_Saathi_TitleMedium)
            })
            textCol.addView(TextView(this).apply {
                text = getString(preset.descRes)
                setTextAppearance(R.style.TextAppearance_Saathi_BodyMedium)
            })
            row.addView(
                textCol,
                LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f),
            )
            val previewBtn = ImageButton(this).apply {
                setImageResource(R.drawable.ic_volume_up)
                setBackgroundResource(R.drawable.bg_glass_icon_btn)
                setColorFilter(ContextCompat.getColor(context, R.color.token_primary))
                contentDescription = "${getString(R.string.action_preview_voice)} ${getString(preset.nameRes)}"
                setPadding(dp(12), dp(12), dp(12), dp(12))
                setOnClickListener {
                    previewSelectedVoice(preset.id)
                }
            }
            row.addView(previewBtn, LinearLayout.LayoutParams(dp(48), dp(48)))
            voicePresetsContainer.addView(
                row,
                LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = dp(8) },
            )
        }

        languagesListContainer.removeAllViews()
        LanguageRegistry.supported.forEach { entry ->
            val selected = entry.locale.equals(currentLocale, ignoreCase = true)
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = android.view.Gravity.CENTER_VERTICAL
                setBackgroundResource(
                    if (selected) R.drawable.bg_list_row_selected else R.drawable.bg_glass_pill
                )
                setPadding(dp(16), dp(12), dp(16), dp(12))
                minimumHeight = dp(56)
                isClickable = true
                isFocusable = true
                setOnClickListener {
                    selectLanguage(entry.locale)
                    renderLanguageAndVoiceLists()
                }
            }
            val textCol = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
            }
            textCol.addView(TextView(this).apply {
                text = entry.nativeName
                setTextAppearance(R.style.TextAppearance_Saathi_TitleMedium)
            })
            val subtitleParts = mutableListOf(entry.englishName)
            if (entry.isRtl) subtitleParts.add(getString(R.string.lang_badge_rtl))
            if (entry.voiceExperimental) subtitleParts.add(getString(R.string.lang_badge_beta))
            textCol.addView(TextView(this).apply {
                text = subtitleParts.joinToString(" · ")
                setTextAppearance(R.style.TextAppearance_Saathi_BodyMedium)
            })
            row.addView(
                textCol,
                LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f),
            )
            if (selected) {
                row.addView(
                    ImageView(this).apply {
                        setImageResource(R.drawable.ic_check)
                        setColorFilter(ContextCompat.getColor(context, R.color.token_primary))
                        contentDescription = getString(R.string.lang_badge_selected)
                    },
                    LinearLayout.LayoutParams(dp(24), dp(24)),
                )
            }
            languagesListContainer.addView(
                row,
                LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = dp(8) },
            )
        }
    }

    // Screen 9: Settings
    private fun setupSettingsScreen() {
        findViewById<ImageButton>(R.id.settingsBackButton).setOnClickListener {
            if (!router.navigateBack()) router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }

        themeSystemButton.setOnClickListener { selectTheme(ThemeMode.SYSTEM) }
        themeLightButton.setOnClickListener { selectTheme(ThemeMode.LIGHT) }
        themeDarkButton.setOnClickListener { selectTheme(ThemeMode.DARK) }

        reducedMotionSwitch.setOnCheckedChangeListener { _, checked ->
            UiPreferences.saveReducedMotion(this, checked)
            applyReducedMotionSetting(checked)
        }

        settingsPaceSlow.setOnClickListener { setSpeechPace(SpeechPace.SLOW) }
        settingsPaceNormal.setOnClickListener { setSpeechPace(SpeechPace.NORMAL) }
        settingsPaceBrisk.setOnClickListener { setSpeechPace(SpeechPace.BRISK) }
        setupPaceSlider(settingsPaceSlider)

        settingsModeGuideButton.setOnClickListener { selectExecutionMode(ExecutionMode.GUIDE) }
        settingsModeAutoButton.setOnClickListener { selectExecutionMode(ExecutionMode.AUTO) }

        findViewById<View>(R.id.settingsLanguageRow).setOnClickListener {
            router.navigateTo(SaathiScreen.LANGUAGE_VOICE)
        }
        findViewById<View>(R.id.settingsPermissionsRow).setOnClickListener {
            router.navigateTo(SaathiScreen.PERMISSIONS)
        }
        findViewById<View>(R.id.settingsCaregiverRow).setOnClickListener {
            router.navigateTo(SaathiScreen.CAREGIVER_SETUP)
        }

        findViewById<TextView>(R.id.settingsVersionText).text =
            "${getString(R.string.app_name)} v${BuildConfig.VERSION_NAME} (build ${BuildConfig.VERSION_CODE})"
        refreshSettingsUi()
    }

    private fun refreshSettingsUi() {
        val theme = UiPreferences.loadThemeMode(this)
        styleToggleButton(themeSystemButton, theme == ThemeMode.SYSTEM)
        styleToggleButton(themeLightButton, theme == ThemeMode.LIGHT)
        styleToggleButton(themeDarkButton, theme == ThemeMode.DARK)

        reducedMotionSwitch.isChecked = UiPreferences.loadReducedMotion(this)
        refreshCaregiverPaceButtons()

        val lang = LanguageRegistry.byLocale(SaathiSessionState.locale.value)
        val voice = VoiceCatalog.byId(UiPreferences.loadVoiceId(this))
        settingsLanguageSummary.text = "${lang.nativeName} · ${getString(voice.nameRes)}"
        refreshExecutionModeUi()
    }

    private fun selectExecutionMode(mode: ExecutionMode) {
        val changed = SaathiSessionState.executionMode.value != mode
        UiPreferences.saveExecutionMode(this, mode)
        SaathiSessionState.setExecutionMode(mode)
        refreshExecutionModeUi()
        if (changed && SaathiSessionState.sessionActive.value) {
            SaathiSessionState.send(ExecutionModeMessage(mode))
        }
    }

    private fun refreshExecutionModeUi() {
        val isAuto = SaathiSessionState.executionMode.value == ExecutionMode.AUTO
        if (::homeModeGuideButton.isInitialized) {
            styleToggleButton(homeModeGuideButton, !isAuto)
            styleToggleButton(homeModeAutoButton, isAuto)
        }
        if (::settingsModeGuideButton.isInitialized) {
            styleToggleButton(settingsModeGuideButton, !isAuto)
            styleToggleButton(settingsModeAutoButton, isAuto)
        }
        if (::liveModeToggleButton.isInitialized) {
            liveModeToggleButton.setText(if (isAuto) R.string.mode_auto_short else R.string.mode_guide_short)
            styleToggleButton(liveModeToggleButton, isAuto)
        }
    }

    private fun formatPace(rate: Float): String =
        String.format(Locale.US, "%.2f×", rate)

    private fun setupPaceSlider(slider: SaathiSliderView) {
        slider.setRange(0.65f, 1.5f, 0.05f)
        slider.setPresets(
            floatArrayOf(
                SpeechPace.SLOW.rate,
                SpeechPace.NORMAL.rate,
                SpeechPace.BRISK.rate,
            )
        )
        slider.setValueFormatter(::formatPace)
        val savedRate = UiPreferences.loadSpeechRate(this)
        slider.setValue(savedRate, notify = false)
        slider.setReducedMotion(UiPreferences.loadReducedMotion(this))
        slider.onValueChange = { v ->
            updatePaceReadoutsAndButtons(v, source = slider)
        }
        slider.onValueChangeFinished = { v ->
            val clamped = v.coerceIn(0.65f, 1.5f)
            UiPreferences.saveSpeechRate(this, clamped)
            val voiceId = UiPreferences.loadVoiceId(this)
            SaathiSessionState.setVoiceConfig(voiceId, clamped)
            if (SaathiSessionState.sessionActive.value) {
                SaathiSessionState.send(
                    VoiceConfigMessage(
                        locale = SaathiSessionState.locale.value,
                        voiceId = voiceId,
                        speechRate = clamped,
                    )
                )
            }
            updatePaceReadoutsAndButtons(clamped, source = null)
            previewSelectedVoice(voiceId)
        }
    }

    private fun updatePaceReadoutsAndButtons(rate: Float, source: SaathiSliderView?) {
        val formatted = formatPace(rate)
        if (::settingsPaceValueText.isInitialized) settingsPaceValueText.text = formatted
        if (::caregiverPaceValueText.isInitialized) caregiverPaceValueText.text = formatted
        if (::settingsPaceSlider.isInitialized && source !== settingsPaceSlider) {
            settingsPaceSlider.setValue(rate, notify = false)
        }
        if (::caregiverPaceSlider.isInitialized && source !== caregiverPaceSlider) {
            caregiverPaceSlider.setValue(rate, notify = false)
        }
        val pace = SpeechPace.fromRate(rate)
        listOf(
            caregiverPaceSlow to (pace == SpeechPace.SLOW),
            caregiverPaceNormal to (pace == SpeechPace.NORMAL),
            caregiverPaceBrisk to (pace == SpeechPace.BRISK),
            settingsPaceSlow to (pace == SpeechPace.SLOW),
            settingsPaceNormal to (pace == SpeechPace.NORMAL),
            settingsPaceBrisk to (pace == SpeechPace.BRISK),
        ).forEach { (btn, selected) -> styleToggleButton(btn, selected) }
    }

    private fun refreshCaregiverPaceButtons() {
        updatePaceReadoutsAndButtons(UiPreferences.loadSpeechRate(this), source = null)
    }

    private fun styleToggleButton(button: Button, selected: Boolean) {
        button.setBackgroundResource(if (selected) R.drawable.bg_btn_tonal else R.drawable.bg_btn_secondary)
        val colorRes = when {
            !button.isEnabled -> R.color.token_disabled_ink
            selected -> R.color.token_on_primary_container
            else -> R.color.token_primary
        }
        button.setTextColor(ContextCompat.getColor(this, colorRes))
    }

    // Screens 10, 11, 12, 13
    private fun setupRecoveryAndStateScreens() {
        findViewById<Button>(R.id.connectivityRetryButton).setOnClickListener {
            startGuidanceSession()
            router.navigateTo(SaathiScreen.SKYLIVE, pushBackStack = false)
        }
        findViewById<Button>(R.id.connectivityLocalButton).setOnClickListener {
            SaathiSessionState.setLatestError(null)
            router.navigateTo(SaathiScreen.SKYLIVE, pushBackStack = false)
            onboardingSpeaker.speakForce(
                KEY_LOCAL_FALLBACK,
                getString(R.string.live_placeholder_caption),
                SaathiSessionState.locale.value,
                UiPreferences.loadVoiceId(this),
                UiPreferences.loadSpeechRate(this),
            )
        }
        findViewById<Button>(R.id.connectivityHomeButton).setOnClickListener {
            router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }

        findViewById<Button>(R.id.privacyResumeSafelyButton).setOnClickListener {
            val resumed = if (SaathiSessionState.privacyRestricted.value) {
                SaathiSessionState.confirmSafeResume()
            } else {
                resumeSession()
                true
            }
            if (resumed) {
                router.navigateTo(SaathiScreen.SKYLIVE, pushBackStack = false)
            } else {
                privacyModeBodyText.setText(R.string.privacy_mode_body)
                AccessibilityHelpers.announce(privacyModeBodyText, getString(R.string.privacy_mode_body))
            }
        }
        findViewById<Button>(R.id.privacyEndSessionButton).setOnClickListener {
            stopGuidanceSession()
            router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }

        findViewById<Button>(R.id.completionAskMoreButton).setOnClickListener {
            val completion = SaathiSessionState.latestCompletion.value
            val nextStep = completion?.suggestedNextStep?.takeIf { it.isNotBlank() }
            SaathiSessionState.setLatestCompletion(null)
            if (nextStep != null) {
                sendTextCommand(nextStep)
                router.navigateTo(SaathiScreen.SKYLIVE, pushBackStack = false)
            } else {
                router.navigateTo(SaathiScreen.HOME, clearStack = true)
            }
        }
        findViewById<Button>(R.id.completionFinishButton).setOnClickListener {
            SaathiSessionState.setLatestCompletion(null)
            stopGuidanceSession()
            router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }

        errorRecoveryButton.setOnClickListener {
            SaathiSessionState.setLatestError(null)
            startGuidanceSession()
            router.navigateTo(SaathiScreen.SKYLIVE, pushBackStack = false)
        }
        findViewById<Button>(R.id.errorHomeButton).setOnClickListener {
            SaathiSessionState.setLatestError(null)
            router.navigateTo(SaathiScreen.HOME, clearStack = true)
        }
    }

    private fun selectTheme(mode: ThemeMode) {
        UiPreferences.saveThemeMode(this, mode)
        refreshSettingsUi()
        val nightMode = AccessibilityHelpers.toNightMode(mode)
        AccessibilityHelpers.applyThemeMode(mode)
        if (delegate.localNightMode != nightMode) {
            delegate.localNightMode = nightMode
        }
    }

    private fun setSpeechPace(pace: SpeechPace) {
        UiPreferences.saveSpeechRate(this, pace.rate)
        val voiceId = UiPreferences.loadVoiceId(this)
        SaathiSessionState.setVoiceConfig(voiceId, pace.rate)
        if (SaathiSessionState.sessionActive.value) {
            SaathiSessionState.send(
                VoiceConfigMessage(
                    locale = SaathiSessionState.locale.value,
                    voiceId = voiceId,
                    speechRate = pace.rate,
                )
            )
        }
        refreshCaregiverPaceButtons()
        previewSelectedVoice(voiceId)
    }

    private fun selectVoice(voiceId: String) {
        UiPreferences.saveVoiceId(this, voiceId)
        val rate = UiPreferences.loadSpeechRate(this)
        SaathiSessionState.setVoiceConfig(voiceId, rate)
        if (SaathiSessionState.sessionActive.value) {
            SaathiSessionState.send(
                VoiceConfigMessage(
                    locale = SaathiSessionState.locale.value,
                    voiceId = voiceId,
                    speechRate = rate,
                )
            )
        }
        refreshSettingsUi()
        previewSelectedVoice(voiceId)
    }

    private fun previewSelectedVoice(voiceId: String) {
        val locale = SaathiSessionState.locale.value
        val rate = UiPreferences.loadSpeechRate(this)
        SaathiSessionState.setVoiceConfig(voiceId, rate)
        val sample = getString(R.string.voice_preview_sample)
        val previewHandler = SaathiSessionState.voicePreviewHandler
        if (previewHandler != null) {
            previewHandler.invoke(sample, locale, rate)
        } else {
            onboardingSpeaker.speakForce("voice_$voiceId", sample, locale, voiceId, rate)
        }
    }

    private fun selectLanguage(locale: String) {
        val changed = !SaathiSessionState.locale.value.equals(locale, ignoreCase = true)
        onboardingSpeaker.stop()
        LanguageRegistry.saveLocale(this, locale)
        SaathiSessionState.setLocale(locale)
        applyLocaleDirection(locale)
        refreshSettingsUi()
        if (changed && SaathiSessionState.sessionActive.value) {
            val gen = SaathiSessionState.nextPlaybackGen()
            SaathiSessionState.audioInterruptHandler?.invoke(gen)
            SaathiSessionState.send(InterruptMessage(InterruptReason.LANGUAGE_CHANGE, gen))
            SaathiSessionState.send(LanguageMessage(locale, LanguageSource.MANUAL))
            SaathiSessionState.send(
                VoiceConfigMessage(
                    locale = locale,
                    voiceId = UiPreferences.loadVoiceId(this),
                    speechRate = UiPreferences.loadSpeechRate(this),
                )
            )
        }
    }

    private fun applyLocaleDirection(locale: String) {
        val entry = LanguageRegistry.byLocale(locale)
        rootContainer.layoutDirection =
            if (entry.isRtl) View.LAYOUT_DIRECTION_RTL else View.LAYOUT_DIRECTION_LTR
    }

    private fun applyReducedMotionSetting(userPref: Boolean) {
        splashOrb.setReducedMotion(userPref)
        homeHeroOrb.setReducedMotion(userPref)
        liveOrbView.setReducedMotion(userPref)
        liveShimmerRow1.setReducedMotion(userPref)
        liveShimmerRow2.setReducedMotion(userPref)
        liveShimmerRow3.setReducedMotion(userPref)
        if (::settingsPaceSlider.isInitialized) settingsPaceSlider.setReducedMotion(userPref)
        if (::caregiverPaceSlider.isInitialized) caregiverPaceSlider.setReducedMotion(userPref)
        updateHomeLogoAnimation(userPref)
    }

    private fun updateHomeLogoAnimation(reducedMotion: Boolean) {
        homeLogoAnimator?.cancel()
        homeLogoAnimator = null
        if (!::homeBrandLogo.isInitialized) return
        if (reducedMotion || !ValueAnimator.areAnimatorsEnabled()) {
            homeBrandLogo.scaleX = 1f
            homeBrandLogo.scaleY = 1f
            homeBrandLogo.alpha = 1f
            return
        }
        val interp = AccelerateDecelerateInterpolator()
        val scaleX = ObjectAnimator.ofFloat(homeBrandLogo, View.SCALE_X, 1f, 1.055f, 1f).apply {
            duration = 3600L
            repeatCount = ValueAnimator.INFINITE
            interpolator = interp
        }
        val scaleY = ObjectAnimator.ofFloat(homeBrandLogo, View.SCALE_Y, 1f, 1.055f, 1f).apply {
            duration = 3600L
            repeatCount = ValueAnimator.INFINITE
            interpolator = interp
        }
        val alpha = ObjectAnimator.ofFloat(homeBrandLogo, View.ALPHA, 0.94f, 1f, 0.94f).apply {
            duration = 3600L
            repeatCount = ValueAnimator.INFINITE
            interpolator = interp
        }
        homeLogoAnimator = AnimatorSet().apply {
            playTogether(scaleX, scaleY, alpha)
            start()
        }
    }

    private fun startGuidanceSession() {
        val wsUrl = SaathiSessionState.wsUrl.value.trim()
        if (!wsUrl.startsWith("ws://") && !wsUrl.startsWith("wss://")) {
            showFriendlyError(getString(R.string.error_invalid_ws_url))
            return
        }
        SaathiSessionState.setLatestError(null)
        waitingForFirstCaption = pendingPromptAfterConnect.get() == null
        val locale = SaathiSessionState.locale.value
        val voiceId = UiPreferences.loadVoiceId(this)
        val speechRate = UiPreferences.loadSpeechRate(this)
        SaathiSessionState.setVoiceConfig(voiceId, speechRate)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        if (hasMicPermission()) {
            textFallbackWsClient?.shutdown()
            textFallbackWsClient = null
            val authToken = UiPreferences.loadSessionAuthToken(this)
            val startIntent = Intent(this, SaathiMicrophoneService::class.java)
                .setAction(SaathiMicrophoneService.ACTION_START)
                .putExtra(SaathiMicrophoneService.EXTRA_WS_URL, wsUrl)
                .putExtra(SaathiMicrophoneService.EXTRA_LOCALE, locale)
                .putExtra(SaathiMicrophoneService.EXTRA_VOICE_ID, voiceId)
                .putExtra(SaathiMicrophoneService.EXTRA_SPEECH_RATE, speechRate)
            if (!authToken.isNullOrBlank()) {
                startIntent.putExtra(SaathiMicrophoneService.EXTRA_AUTH_TOKEN, authToken)
            }
            ContextCompat.startForegroundService(this, startIntent)
        } else {
            SaathiSessionState.setLatestError(getString(R.string.error_mic_denied_fallback))
            startTextOnlySession(wsUrl, locale)
        }
    }

    private fun startTextOnlySession(wsUrl: String, locale: String) {
        textFallbackWsClient?.shutdown()
        val client = SaathiWsClient(object : SaathiWsClient.Listener {
            override fun onOpen() {
                val currentLocale = SaathiSessionState.locale.value.ifBlank { locale }
                SaathiSessionState.send(
                    StartMessage(
                        clientKind = ClientKind.ANDROID_CLOCK,
                        locale = currentLocale,
                        micAvailable = false,
                        goal = null,
                        mode = AgentMode.AUTO,
                    )
                )
                SaathiSessionState.send(
                    VoiceConfigMessage(
                        locale = currentLocale,
                        voiceId = SaathiSessionState.voiceId.value,
                        speechRate = SaathiSessionState.speechRate.value,
                    )
                )
                SaathiSessionState.send(
                    ExecutionModeMessage(SaathiSessionState.executionMode.value)
                )
                pendingPromptAfterConnect.getAndSet(null)?.let { prompt ->
                    sendTextCommand(prompt)
                }
            }

            override fun onServerMessage(message: ServerMessage) {
                when (message) {
                    is SessionReadyMessage -> {
                        SaathiSessionState.setMode(message.mode)
                        SaathiSessionState.setLocale(message.locale)
                        SaathiSessionState.setStatus(SessionStatus.LISTENING)
                        SaathiSessionState.forceInspectHandler?.invoke()
                    }
                    is StateMessage -> {
                        SaathiSessionState.playbackGen.set(message.playbackGen)
                        SaathiSessionState.setStatus(message.status)
                    }
                    is SessionStateMessage -> {
                        SaathiSessionState.playbackGen.set(message.playbackGen)
                        SaathiSessionState.transitionPhase(message.phase, message.reason.orEmpty())
                    }
                    is GoalMessage -> SaathiSessionState.setLatestGoal(message)
                    is HintMessage -> {
                        SaathiSessionState.guidanceRev.set(message.guidanceRev)
                        SaathiSessionState.setLatestHint(message)
                        if (message.locale.isNotBlank() && message.locale != SaathiSessionState.locale.value) {
                            SaathiSessionState.setLocale(message.locale)
                            LanguageRegistry.saveLocale(this@MainActivity, message.locale)
                        }
                    }
                    is AgentGuidanceMessage -> {
                        SaathiSessionState.setLatestGuidance(message)
                    }
                    is TaskCompletedMessage -> {
                        SaathiSessionState.setLatestCompletion(message)
                    }
                    is HighlightMessage -> SaathiSessionState.highlightRenderer?.invoke(message)
                    is PerformActionMessage -> {
                        if (!SaathiSessionState.privacyRestricted.value) {
                            SaathiSessionState.actionExecutor?.invoke(message)
                        }
                    }
                    is ClearHighlightMessage -> SaathiSessionState.highlightClearer?.invoke(message.reason)
                    is TranscriptMessage -> SaathiSessionState.setLatestTranscript(message)
                    is ErrorMessage -> SaathiSessionState.setLatestError(message.message)
                    is TypedErrorMessage -> SaathiSessionState.setLatestError(message.userMessage)
                    is StoppedMessage -> SaathiSessionState.setSessionActive(false)
                    else -> Unit
                }
            }

            override fun onAudioChunk(pcm24kLeMono: ByteArray) = Unit

            override fun onClosed(reason: String) {
                SaathiSessionState.setSessionActive(false)
            }

            override fun onFailure(message: String) {
                SaathiSessionState.setLatestError(message)
                SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
            }
        })
        textFallbackWsClient = client
        SaathiSessionState.messageSender = { msg -> client.send(msg) }
        SaathiSessionState.resetRevisions()
        SaathiSessionState.setPaused(null)
        SaathiSessionState.setSessionActive(true)
        SaathiSessionState.setStatus(SessionStatus.THINKING)
        val authToken = UiPreferences.loadSessionAuthToken(this)
        client.connect(wsUrl, authToken = authToken)
    }

    private fun resumeSession() {
        if (textFallbackWsClient != null) {
            SaathiSessionState.setPaused(null)
            SaathiSessionState.setStatus(SessionStatus.LISTENING)
            SaathiSessionState.send(ResumeMessage("user_resume"))
        } else {
            val intent = Intent(this, SaathiMicrophoneService::class.java)
                .setAction(SaathiMicrophoneService.ACTION_RESUME)
            startService(intent)
        }
    }

    private fun stopGuidanceSession() {
        pendingPromptAfterConnect.set(null)
        waitingForFirstCaption = false
        if (textFallbackWsClient != null) {
            SaathiSessionState.send(StopMessage("user_stop"))
            textFallbackWsClient?.shutdown()
            textFallbackWsClient = null
            SaathiSessionState.setSessionActive(false)
        } else {
            val stopIntent = Intent(this, SaathiMicrophoneService::class.java)
                .setAction(SaathiMicrophoneService.ACTION_STOP)
            startService(stopIntent)
            SaathiSessionState.setSessionActive(false)
        }
    }

    private fun sendTextCommand(raw: String) {
        val text = raw.trim().take(400)
        if (text.isEmpty()) return
        if (!SaathiSessionState.sessionActive.value) {
            pendingPromptAfterConnect.set(text)
            startGuidanceSession()
            return
        }
        val gen = SaathiSessionState.nextPlaybackGen()
        SaathiSessionState.audioInterruptHandler?.invoke(gen)
        SaathiSessionState.send(InterruptMessage(InterruptReason.BARGE_IN, gen))
        val screenVersion = SaathiSessionState.screenRev.get().coerceAtLeast(0)
        val nextGoalRev = SaathiSessionState.goalRev.incrementAndGet()
        SaathiSessionState.setActiveTaskIntent(text)
        SaathiSessionState.send(
            TaskIntentMessage(
                intentText = text,
                locale = SaathiSessionState.locale.value,
                screenVersion = screenVersion,
                goalRev = nextGoalRev,
            )
        )
        if (SaathiSessionState.inClockForeground.value &&
            SaathiSessionState.latestUniversalExtraction == null
        ) {
            SaathiSessionState.send(
                TextInputMessage(
                    text = text,
                    screenRev = screenVersion,
                    goalRev = nextGoalRev,
                )
            )
        }
    }

    private fun showFriendlyError(raw: String?) {
        errorTitleText.setText(R.string.error_title)
        errorBodyText.text = AccessibilityHelpers.toFriendlyError(this, raw)
        router.navigateTo(SaathiScreen.ERROR, pushBackStack = false)
    }

    private fun refreshPermissionBadges() {
        val a11yOn = isSaathiAccessibilityEnabled()
        val micOn = hasMicPermission()
        SaathiSessionState.setAccessibilityEnabled(a11yOn)
        SaathiSessionState.setMicPermissionGranted(micOn)

        a11yStatusText.setText(if (a11yOn) R.string.status_a11y_on else R.string.status_a11y_off)
        a11yStatusText.setBackgroundResource(if (a11yOn) R.drawable.bg_pill_ok else R.drawable.bg_pill_warn)
        a11yStatusText.setTextColor(
            ContextCompat.getColor(
                this,
                if (a11yOn) R.color.token_on_success_container else R.color.token_on_warning_container,
            )
        )
        micStatusText.setText(if (micOn) R.string.status_mic_on else R.string.status_mic_off)
        micStatusText.setBackgroundResource(if (micOn) R.drawable.bg_pill_ok else R.drawable.bg_pill_warn)
        micStatusText.setTextColor(
            ContextCompat.getColor(
                this,
                if (micOn) R.color.token_on_success_container else R.color.token_on_warning_container,
            )
        )
        homeSetupReminderCard.visibility = if (!a11yOn || !micOn) View.VISIBLE else View.GONE
    }

    private fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    private fun isSaathiAccessibilityEnabled(): Boolean {
        val am = getSystemService(ACCESSIBILITY_SERVICE) as? AccessibilityManager ?: return false
        val enabledServices = am.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
        return enabledServices.any { it.resolveInfo?.serviceInfo?.packageName == packageName }
    }

    private fun updatePauseResumeButtons() {
        val active = SaathiSessionState.sessionActive.value
        val paused = SaathiSessionState.pausedReason.value != null
        pauseButton.visibility = if (active && !paused) View.VISIBLE else View.GONE
        resumeButton.visibility = if (active && paused) View.VISIBLE else View.GONE
    }

    private fun updateLiveStageTint(state: LiquidGlassOrbView.OrbState) {
        if (lastRenderedTintState == state) return
        lastRenderedTintState = state
        val isDark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) ==
            Configuration.UI_MODE_NIGHT_YES
        val baseColor = when (state) {
            LiquidGlassOrbView.OrbState.SPEAKING,
            LiquidGlassOrbView.OrbState.WAITING_FOR_USER ->
                ContextCompat.getColor(this, R.color.token_highlight_amber)
            LiquidGlassOrbView.OrbState.PRIVACY_MODE ->
                ContextCompat.getColor(this, R.color.token_privacy)
            LiquidGlassOrbView.OrbState.COMPLETED ->
                ContextCompat.getColor(this, R.color.token_success)
            LiquidGlassOrbView.OrbState.RECONNECTING ->
                ContextCompat.getColor(this, R.color.token_ink_tertiary)
            else ->
                ContextCompat.getColor(this, R.color.token_primary)
        }
        val alpha = if (isDark) 44 else 30
        val centerTint = Color.argb(alpha, Color.red(baseColor), Color.green(baseColor), Color.blue(baseColor))
        val gradient = GradientDrawable().apply {
            gradientType = GradientDrawable.RADIAL_GRADIENT
            setGradientCenter(0.5f, 0.34f)
            gradientRadius = dp(280).toFloat()
            colors = intArrayOf(centerTint, Color.TRANSPARENT)
        }
        liveStageTintView.background = gradient
    }

    private fun updateLiveOrbAndLabels(phase: SessionPhase) {
        val orbState: LiquidGlassOrbView.OrbState
        val labelRes: Int
        val statusRes: Int
        val isConnecting = phase == SessionPhase.INITIALIZING || phase == SessionPhase.CONNECTING
        val isThinking = phase == SessionPhase.PROCESSING || isConnecting
        when {
            SaathiSessionState.privacyRestricted.value || phase == SessionPhase.PRIVACY_RESTRICTED -> {
                orbState = LiquidGlassOrbView.OrbState.PRIVACY_MODE
                labelRes = R.string.live_state_privacy
                statusRes = R.string.home_status_paused
            }
            SaathiSessionState.reconnectingAttempt.value > 0 || phase == SessionPhase.RECONNECTING -> {
                orbState = LiquidGlassOrbView.OrbState.RECONNECTING
                labelRes = R.string.live_state_reconnecting
                statusRes = R.string.home_status_connecting
            }
            phase == SessionPhase.OFFLINE -> {
                orbState = LiquidGlassOrbView.OrbState.RECONNECTING
                labelRes = R.string.live_state_reconnecting
                statusRes = R.string.home_status_offline
            }
            phase == SessionPhase.LISTENING -> {
                orbState = LiquidGlassOrbView.OrbState.LISTENING
                labelRes = R.string.live_state_listening
                statusRes = R.string.home_status_active
            }
            isThinking -> {
                orbState = LiquidGlassOrbView.OrbState.UNDERSTANDING
                labelRes = R.string.live_state_understanding
                statusRes = R.string.home_status_connecting
            }
            phase == SessionPhase.SPEAKING -> {
                orbState = LiquidGlassOrbView.OrbState.SPEAKING
                labelRes = R.string.live_state_speaking
                statusRes = R.string.home_status_active
            }
            phase == SessionPhase.WAITING_FOR_USER || phase == SessionPhase.PAUSED -> {
                orbState = LiquidGlassOrbView.OrbState.WAITING_FOR_USER
                labelRes = R.string.live_state_waiting
                statusRes = R.string.home_status_paused
            }
            SaathiSessionState.latestCompletion.value != null -> {
                orbState = LiquidGlassOrbView.OrbState.COMPLETED
                labelRes = R.string.live_state_completed
                statusRes = R.string.home_status_ready
            }
            else -> {
                orbState = LiquidGlassOrbView.OrbState.IDLE
                labelRes = R.string.live_state_idle
                statusRes = R.string.home_status_ready
            }
        }
        liveOrbView.setState(orbState)
        liveOrbView.setLoading(isConnecting)
        updateLiveStageTint(orbState)

        val showShimmer = isConnecting || (isThinking && waitingForFirstCaption)
        liveCaptionShimmer.visibility = if (showShimmer) View.VISIBLE else View.GONE
        latestHintText.visibility = if (showShimmer) View.GONE else View.VISIBLE

        liveStatePill.setText(labelRes)
        liveStateHeadline.setText(labelRes)
        homeStatusLabel.setText(statusRes)
        homeStatusDot.backgroundTintList = ContextCompat.getColorStateList(
            this,
            when (orbState) {
                LiquidGlassOrbView.OrbState.RECONNECTING,
                LiquidGlassOrbView.OrbState.WAITING_FOR_USER -> R.color.token_highlight_amber
                else -> R.color.token_primary
            },
        )
    }

    private fun observeSessionState() {
        lifecycleScope.launch {
            onboardingSpeaker.speakingKey.collectLatest { key ->
                onboardingListenButton.setText(
                    if (key == KEY_LISTEN_ONBOARDING) R.string.action_stop_listening else R.string.action_listen
                )
                listenA11yButton.setText(
                    if (key == KEY_LISTEN_A11Y) R.string.action_stop_listening else R.string.action_listen
                )
                listenMicButton.setText(
                    if (key == KEY_LISTEN_MIC) R.string.action_stop_listening else R.string.action_listen
                )
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.locale.collectLatest { loc ->
                if (loc.isBlank()) return@collectLatest
                if (LanguageRegistry.loadSavedLocale(this@MainActivity) != loc) {
                    LanguageRegistry.saveLocale(this@MainActivity, loc)
                }
                applyLocaleDirection(loc)
                refreshSettingsUi()
                if (::voicePresetsContainer.isInitialized && ::languagesListContainer.isInitialized) {
                    renderLanguageAndVoiceLists()
                }
                if (::caregiverLanguageSpinner.isInitialized) {
                    val idx = LanguageRegistry.supported.indexOfFirst {
                        it.locale.equals(loc, ignoreCase = true)
                    }
                    if (idx >= 0 && lastCaregiverLangIndex != idx) {
                        lastCaregiverLangIndex = idx
                        caregiverLanguageSpinner.setSelection(idx, false)
                    }
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.sessionActive.collectLatest {
                updatePauseResumeButtons()
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.pausedReason.collectLatest {
                updatePauseResumeButtons()
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.sessionPhase.collectLatest { phase ->
                updateLiveOrbAndLabels(phase)
                if (phase == SessionPhase.LISTENING && SaathiSessionState.sessionActive.value) {
                    pendingPromptAfterConnect.getAndSet(null)?.let { prompt ->
                        sendTextCommand(prompt)
                    }
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.privacyRestricted.collectLatest { restricted ->
                updateLiveOrbAndLabels(SaathiSessionState.sessionPhase.value)
                if (restricted && router.currentScreen != SaathiScreen.PRIVACY_MODE &&
                    router.currentScreen != SaathiScreen.SPLASH
                ) {
                    val custom = SaathiSessionState.privacyUserMessage.value
                    privacyModeBodyText.text =
                        if (!custom.isNullOrBlank()) custom else getString(R.string.privacy_mode_body)
                    router.navigateTo(SaathiScreen.PRIVACY_MODE, pushBackStack = false)
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.reconnectingAttempt.collectLatest { attempt ->
                updateLiveOrbAndLabels(SaathiSessionState.sessionPhase.value)
                if (attempt > 0) {
                    homeReconnectBanner.visibility = View.VISIBLE
                    homeReconnectBannerText.setText(R.string.reconnecting_banner)
                    connectivityTitleText.setText(R.string.connectivity_title)
                    connectivityBodyText.setText(R.string.connectivity_body)
                } else {
                    homeReconnectBanner.visibility = View.GONE
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.latestGuidance.collectLatest { guidance ->
                if (guidance != null && guidance.spokenInstruction.isNotBlank()) {
                    waitingForFirstCaption = false
                    lastHintUpdatedAtMs = System.currentTimeMillis()
                    latestHintText.text = guidance.spokenInstruction
                    liveCaptionShimmer.visibility = View.GONE
                    latestHintText.visibility = View.VISIBLE
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.latestHint.collectLatest { hint ->
                if (hint != null && hint.text.isNotBlank()) {
                    waitingForFirstCaption = false
                    lastHintUpdatedAtMs = System.currentTimeMillis()
                    latestHintText.text = hint.text
                    liveCaptionShimmer.visibility = View.GONE
                    latestHintText.visibility = View.VISIBLE
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.latestTranscript.collectLatest { transcript ->
                if (transcript != null &&
                    transcript.role == TranscriptRole.ASSISTANT &&
                    transcript.text.isNotBlank()
                ) {
                    val now = System.currentTimeMillis()
                    if (now >= lastHintUpdatedAtMs || !transcript.final) {
                        waitingForFirstCaption = false
                        if (latestHintText.text?.toString() != transcript.text) {
                            latestHintText.text = transcript.text
                        }
                        liveCaptionShimmer.visibility = View.GONE
                        latestHintText.visibility = View.VISIBLE
                    }
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.latestCompletion.collectLatest { completion ->
                if (completion != null && router.currentScreen == SaathiScreen.SKYLIVE) {
                    val offerNext = completion.suggestedNextStep?.takeIf { it.isNotBlank() }
                    completionBodyText.text = (completion.offerPrompt?.takeIf { it.isNotBlank() }
                        ?: completion.summary).ifBlank {
                        getString(R.string.completion_body_default)
                    }
                    findViewById<Button>(R.id.completionAskMoreButton).setText(
                        if (offerNext != null) R.string.completion_continue_next else R.string.completion_ask_more
                    )
                    router.navigateTo(SaathiScreen.COMPLETION, pushBackStack = false)
                }
            }
        }
        lifecycleScope.launch {
            SaathiSessionState.latestError.collectLatest { err ->
                if (err.isNullOrBlank()) {
                    liveInlineErrorText.visibility = View.GONE
                } else {
                    val friendly = AccessibilityHelpers.toFriendlyError(this@MainActivity, err)
                    liveInlineErrorText.text = friendly
                    liveInlineErrorText.visibility = View.VISIBLE
                }
            }
        }
        if (BuildConfig.DEBUG) {
            lifecycleScope.launch {
                SaathiSessionState.audioDiagnostics.collectLatest { snap ->
                    if (::audioDiagnosticsText.isInitialized) {
                        audioDiagnosticsText.text = formatAudioDiagnostics(snap)
                    }
                }
            }
        }
    }

    private fun formatAudioDiagnostics(snap: AudioDiagnosticsSnapshot): String = buildString {
        appendLine("category: ${snap.currentNarrationCategory}")
        appendLine("narrationId: ${snap.activeNarrationId ?: "-"}")
        appendLine("playbackGen: ${snap.playbackGeneration}")
        appendLine("activeScreenVer: ${snap.activeScreenVersion}")
        appendLine("sourceScreenVer: ${snap.sourceScreenVersion}")
        appendLine("bufferedAudioMs: ${"%.1f".format(Locale.US, snap.bufferedAudioMs)}")
        appendLine("audioTrackPendingMs: ${"%.1f".format(Locale.US, snap.audioTrackPendingMs)}")
        appendLine("chunksReceived: ${snap.chunksReceived}")
        appendLine("chunksPlayed: ${snap.chunksPlayed}")
        appendLine("cancelledUtterances: ${snap.cancelledUtterances}")
        appendLine("stalePacketsRejected: ${snap.stalePacketsRejected}")
        appendLine("audioUnderruns: ${snap.audioUnderruns}")
        appendLine("modelInferenceLatencyMs: ${snap.modelInferenceLatencyMs}")
        appendLine("firstAudioChunkLatencyMs: ${snap.firstAudioChunkLatencyMs}")
        appendLine("playbackStartLatencyMs: ${snap.playbackStartLatencyMs}")
        appendLine("actionExecutionElapsedMs: ${snap.actionExecutionElapsedMs}")
        append("narrationToActionSkewMs: ${snap.narrationToActionSkewMs}")
    }

    private fun dp(value: Int): Int =
        (value * resources.displayMetrics.density).toInt()

    private data class OnboardingStep(
        val iconRes: Int,
        val badgeRes: Int,
        val titleRes: Int,
        val bodyRes: Int,
    )

    companion object {
        const val EXTRA_OPEN_SCREEN = "saathi_open_screen"
        const val SCREEN_ARG_PRIVACY = "privacy"
        const val SCREEN_ARG_HUMAN_HELP = "human_help"
        private const val KEY_SAVED_SCREEN = "saathi_saved_screen"
        private const val KEY_SAVED_ONBOARDING_STEP = "saathi_saved_onboarding_step"
        private const val SPLASH_DURATION_MS = 850L
        private const val KEY_LISTEN_ONBOARDING = "onboarding"
        private const val KEY_LISTEN_A11Y = "a11y"
        private const val KEY_LISTEN_MIC = "mic"
        private const val KEY_LOCAL_FALLBACK = "local_fallback"
    }
}
