import { expect, test, type WebSocketRoute } from "@playwright/test";

interface ReceivedMsg {
  type: string;
  [key: string]: unknown;
}

test.describe("Saathi Web Simulator E2E", () => {
  test("Telugu -> Timer wrong turn -> weekdays interrupt -> Hindi -> Sun then Sat -> persisted + zero stale highlights", async ({
    page,
  }) => {
    const received: ReceivedMsg[] = [];
    let currentScreenRev = 1;
    let currentGoalRev = 0;
    let currentGuidanceRev = 0;
    let activeSocket: WebSocketRoute | null = null;

    let lastControlsMsg: ReceivedMsg | null = null;
    const pendingHints = new Map<string, ReceivedMsg>();

    const sendRenderedFirst = (
      ws: WebSocketRoute,
      requestId: string,
      controlId: string,
      cueLabel: string,
      hintMsg: ReceivedMsg
    ) => {
      pendingHints.set(requestId, hintMsg);
      ws.send(
        JSON.stringify({
          type: "highlight",
          requestId,
          controlId,
          screenRev: currentScreenRev,
          goalRev: currentGoalRev,
          guidanceRev: currentGuidanceRev,
          cueLabel,
        })
      );
    };

    const evaluateHighlight = (ws: WebSocketRoute) => {
      if (!lastControlsMsg) return;
      currentScreenRev = lastControlsMsg.screenRev as number;
      const controls = lastControlsMsg.controls as Array<{
        id: string;
        kind: string;
        checked: boolean | null;
      }>;
      const screen = lastControlsMsg.screen as string;

      // If on Timer tab, highlight Alarm tab to recover from wrong turn (rendered-first!).
      if (screen === "timer") {
        const tabAlarm = controls.find((c) => c.kind === "tab_alarm");
        if (tabAlarm) {
          currentGuidanceRev += 1;
          sendRenderedFirst(ws, `req_timer_${currentScreenRev}_${currentGuidanceRev}`, tabAlarm.id, "అలారం", {
            type: "hint",
            guidanceRev: currentGuidanceRev,
            screenRev: currentScreenRev,
            goalRev: currentGoalRev,
            locale: "te-IN",
            text: "అలారం ట్యాబ్ నొక్కండి",
            speak: false,
            playbackGen: currentGuidanceRev,
            status: "active",
          });
        }
      }

      // When on alarm_edit with weekday goal active, highlight SU then SA then Save (rendered-first!).
      if (screen === "alarm_edit" && currentGoalRev >= 2) {
        const su = controls.find((c) => c.kind === "day_SU");
        const sa = controls.find((c) => c.kind === "day_SA");
        const save = controls.find((c) => c.kind === "save");
        if (su?.checked === true) {
          currentGuidanceRev += 1;
          sendRenderedFirst(ws, `req_su_${currentScreenRev}_${currentGuidanceRev}`, su.id, "रविवार", {
            type: "hint",
            guidanceRev: currentGuidanceRev,
            screenRev: currentScreenRev,
            goalRev: currentGoalRev,
            locale: "hi-IN",
            text: "पहले रविवार बंद करें",
            speak: false,
            playbackGen: currentGuidanceRev,
            status: "active",
          });
        } else if (sa?.checked === true) {
          currentGuidanceRev += 1;
          sendRenderedFirst(ws, `req_sa_${currentScreenRev}_${currentGuidanceRev}`, sa.id, "शनिवार", {
            type: "hint",
            guidanceRev: currentGuidanceRev,
            screenRev: currentScreenRev,
            goalRev: currentGoalRev,
            locale: "hi-IN",
            text: "अब शनिवार बंद करें",
            speak: false,
            playbackGen: currentGuidanceRev,
            status: "active",
          });
        } else if (save) {
          currentGuidanceRev += 1;
          sendRenderedFirst(ws, `req_save_${currentScreenRev}_${currentGuidanceRev}`, save.id, "सेव", {
            type: "hint",
            guidanceRev: currentGuidanceRev,
            screenRev: currentScreenRev,
            goalRev: currentGoalRev,
            locale: "hi-IN",
            text: "अब सेव करें",
            speak: false,
            playbackGen: currentGuidanceRev,
            status: "active",
          });
        }
      }

      // Verify persisted alarm after save.
      if (screen === "alarm_list" && currentGoalRev >= 2) {
        const persisted = lastControlsMsg.persistedAlarms as Array<{
          hour24: number;
          minute: number;
          days: string[];
          enabled: boolean;
          daysKnown: boolean;
        }>;
        const match = persisted.find(
          (a) =>
            a.hour24 === 6 &&
            a.minute === 30 &&
            a.enabled &&
            a.daysKnown &&
            a.days.join(",") === "MO,TU,WE,TH,FR"
        );
        if (match) {
          currentGuidanceRev += 1;
          ws.send(
            JSON.stringify({
              type: "hint",
              guidanceRev: currentGuidanceRev,
              screenRev: currentScreenRev,
              goalRev: currentGoalRev,
              locale: "hi-IN",
              text: "पुष्ट: सोमवार–शुक्रवार सुबह 6:30 का अलार्म सेव और चालू है।",
              speak: false,
              playbackGen: currentGuidanceRev,
              status: "completed",
            })
          );
        }
      }
    };

    await page.routeWebSocket(/\/ws$/, (ws) => {
      activeSocket = ws;
      ws.onMessage((raw) => {
        if (typeof raw !== "string") return;
        const msg = JSON.parse(raw) as ReceivedMsg;
        received.push(msg);

        if (msg.type === "highlight_result") {
          const reqId = String(msg.requestId);
          const pendingHint = pendingHints.get(reqId);
          if (pendingHint) {
            pendingHints.delete(reqId);
            if (msg.rendered === true) {
              ws.send(JSON.stringify(pendingHint));
            }
          }
          return;
        }

        if (msg.type === "start") {
          ws.send(
            JSON.stringify({
              type: "session_ready",
              sessionId: "e2e-session-1",
              modelId: "deterministic-local",
              mode: "deterministic",
              locale: msg.locale,
              audioInHz: 16000,
              audioOutHz: 24000,
              fixtureMode: false,
            })
          );
          return;
        }

        if (msg.type === "controls") {
          lastControlsMsg = msg;
          evaluateHighlight(ws);
          return;
        }

        if (msg.type === "text_input") {
          const text = String(msg.text);
          if (text.includes("6:30")) {
            currentGoalRev = 1;
            ws.send(
              JSON.stringify({
                type: "goal",
                goalRev: 1,
                hour24: 6,
                minute: 30,
                days: ["SU", "MO", "TU", "WE", "TH", "FR", "SA"],
                enabled: true,
                confirmed: true,
              })
            );
            evaluateHighlight(ws);
          } else if (text.toLowerCase().includes("weekdays") || text.includes("सोमवार")) {
            currentGoalRev = 2;
            ws.send(
              JSON.stringify({
                type: "goal",
                goalRev: 2,
                hour24: 6,
                minute: 30,
                days: ["MO", "TU", "WE", "TH", "FR"],
                enabled: true,
                confirmed: true,
              })
            );
            evaluateHighlight(ws);
          }
        }
      });
    });

    await page.goto("/");

    // Starts in Telugu with explicit Simulated Clock heading and single calm draft chip (no duplicates!).
    await expect(
      page.getByText("Simulated Clock (Demo — Browser cannot inspect other apps)")
    ).toBeVisible();
    await expect(page.getByText("Draft")).toHaveCount(1);
    await expect(page.locator("select")).toHaveCount(1);

    // Start guidance session.
    await page.getByTestId("start-btn").click();
    await expect(page.getByTestId("mode-badge")).toContainText("Local Voice Mode");

    // Initial request: 6:30 AM daily.
    await page.getByTestId("text-fallback-input").fill("6:30 AM daily");
    await page.getByTestId("text-send-btn").click();
    await expect(page.getByTestId("confirmed-goal")).toContainText("6:30 AM");

    // Wrong turn onto Timer tab -> highlight Alarm tab.
    await page.getByRole("tab", { name: "టైమర్" }).click();
    await expect(page.getByTestId("highlight-overlay")).toBeVisible();
    await expect(page.getByTestId("guidance-caption")).toContainText("అలారం ట్యాబ్ నొక్కండి");

    // Clicking Alarm tab immediately clears stale ring.
    await page.getByRole("tab", { name: "అలారం" }).click();
    await expect(page.getByTestId("highlight-overlay")).toHaveCount(0);

    // Verify rendered:true was emitted for timer recovery highlight.
    expect(
      received.some(
        (m) => m.type === "highlight_result" && m.rendered === true && m.reason === null
      )
    ).toBe(true);

    // Open Add alarm, toggle PM -> AM keeping digits 6:30.
    await page.getByRole("button", { name: /అలారం జోడించండి/ }).click();
    // Wait for the debounced controls snapshot after AM toggle so screenRev matches.
    const revBeforeAm = currentScreenRev;
    await page.getByRole("button", { name: "AM", exact: true }).click();
    await expect(page.locator("#alarm-hour-input")).toHaveValue("6");
    await expect(page.locator("#alarm-minute-input")).toHaveValue("30");
    await expect.poll(() => currentScreenRev).toBeGreaterThan(revBeforeAm);

    // Inject a stale highlight referencing old screenRev=1 and assert it is rejected!
    expect(activeSocket).not.toBeNull();
    activeSocket!.send(
      JSON.stringify({
        type: "highlight",
        requestId: "req_stale_test",
        controlId: "r1_add_alarm",
        screenRev: 1,
        goalRev: 0,
        guidanceRev: 0,
        cueLabel: "STALE",
      })
    );
    await expect(page.getByTestId("highlight-overlay")).toHaveCount(0);
    await expect
      .poll(() =>
        received.some(
          (m) =>
            m.type === "highlight_result" &&
            m.requestId === "req_stale_test" &&
            m.rendered === false &&
            m.reason === "stale_screen_rev"
        )
      )
      .toBe(true);

    // Inject a stale highlight referencing old guidanceRev=0 (< currentGuidanceRev=1) and assert rejection!
    activeSocket!.send(
      JSON.stringify({
        type: "highlight",
        requestId: "req_stale_guid_test",
        controlId: `r${currentScreenRev}_am`,
        screenRev: currentScreenRev,
        goalRev: currentGoalRev,
        guidanceRev: 0,
        cueLabel: "STALE_GUID",
      })
    );
    await expect(page.getByTestId("highlight-overlay")).toHaveCount(0);
    await expect
      .poll(() =>
        received.some(
          (m) =>
            m.type === "highlight_result" &&
            m.requestId === "req_stale_guid_test" &&
            m.rendered === false &&
            m.reason === "stale_guidance_rev"
        )
      )
      .toBe(true);

    // Switch language to Hindi.
    await page.locator("#saathi-locale-select").selectOption("hi-IN");
    await expect(page.locator("html")).toHaveAttribute("lang", "hi-IN");
    await expect
      .poll(() =>
        received.some((m) => m.type === "language" && m.locale === "hi-IN")
      )
      .toBe(true);

    // Interrupt with weekdays goal.
    await page.getByTestId("text-fallback-input").fill("weekdays only");
    await page.getByTestId("text-send-btn").click();
    await expect(page.getByTestId("guidance-caption")).toContainText("रविवार");

    // Wait for controls re-sync after goal update -> turn off Sunday, then Saturday, then Save.
    await page.getByLabel("रविवार").uncheck();
    await expect(page.getByTestId("guidance-caption")).toContainText("शनिवार");

    await page.getByLabel("शनिवार").uncheck();
    await expect(page.getByTestId("guidance-caption")).toContainText("सेव करें");

    // Enter a secret personal label and verify it NEVER leaves the browser over WS.
    await page.locator("#local-personal-label").fill("SECRET_PRIVATE_NOTE_123");
    await page.getByRole("button", { name: "सेव करें" }).click();

    await expect(page.getByTestId("guidance-caption")).toContainText("पुष्ट");
    expect(JSON.stringify(received)).not.toContain("SECRET_PRIVATE_NOTE_123");
  });

  test("Mic-denied fallback shows localized error and works via text input", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "mediaDevices", {
        configurable: true,
        value: {
          getUserMedia: async () => {
            const err = new Error("Permission denied");
            err.name = "NotAllowedError";
            throw err;
          },
        },
      });
    });

    const receivedTexts: string[] = [];
    await page.routeWebSocket(/\/ws$/, (ws) => {
      ws.onMessage((raw) => {
        if (typeof raw !== "string") return;
        const msg = JSON.parse(raw) as ReceivedMsg;
        if (msg.type === "start") {
          ws.send(
            JSON.stringify({
              type: "session_ready",
              sessionId: "e2e-mic-denied",
              modelId: "gemini-4-live",
              mode: "gemini_live",
              locale: "en-IN",
              audioInHz: 16000,
              audioOutHz: 24000,
              fixtureMode: false,
            })
          );
        } else if (msg.type === "text_input") {
          receivedTexts.push(String(msg.text));
          ws.send(
            JSON.stringify({
              type: "hint",
              guidanceRev: 1,
              screenRev: msg.screenRev,
              goalRev: msg.goalRev,
              locale: "en-IN",
              text: "Received your request over text fallback.",
              speak: false,
              playbackGen: 1,
              status: "active",
            })
          );
        }
      });
    });

    await page.goto("/");
    await page.locator("#saathi-locale-select").selectOption("en-IN");
    await page.getByTestId("start-btn").click();

    await expect(page.getByTestId("mic-status")).toContainText("Permission denied");
    await expect(page.getByTestId("error-banner")).toContainText("Microphone access was denied");

    await page.getByTestId("text-fallback-input").fill("6:30 AM daily");
    await page.getByTestId("text-send-btn").click();
    await expect(page.getByTestId("guidance-caption")).toContainText(
      "Received your request over text fallback."
    );
    expect(receivedTexts).toEqual(["6:30 AM daily"]);
  });

  test("Voice-assisted onboarding, Floating Assistant Pause/Resume/Repeat/Stop, auto-reposition, and WS reconnect preserving goal", async ({
    page,
  }) => {
    const receivedBySocket: ReceivedMsg[][] = [];
    let connectionCount = 0;

    await page.routeWebSocket(/\/ws$/, (ws) => {
      const idx = connectionCount++;
      const log: ReceivedMsg[] = [];
      receivedBySocket.push(log);

      ws.onMessage((raw) => {
        if (typeof raw !== "string") return;
        const msg = JSON.parse(raw) as ReceivedMsg;
        log.push(msg);

        if (msg.type === "start") {
          ws.send(
            JSON.stringify({
              type: "session_ready",
              sessionId: `e2e-ux-${idx}`,
              modelId: "deterministic-local",
              mode: "deterministic",
              locale: msg.locale,
              audioInHz: 16000,
              audioOutHz: 24000,
              fixtureMode: false,
            })
          );
          if (idx === 0) {
            ws.send(
              JSON.stringify({
                type: "goal",
                goalRev: 1,
                hour24: 6,
                minute: 30,
                days: ["MO", "TU", "WE", "TH", "FR"],
                enabled: true,
                confirmed: true,
              })
            );
          }
          return;
        }

        if (msg.type === "text_input" && msg.text === "__DROP_WS__") {
          ws.close({ code: 1011, reason: "simulated_drop" });
          return;
        }

        if (msg.type === "controls" && idx === 0) {
          const controls = msg.controls as Array<{ id: string; kind: string }>;
          const addBtn = controls.find((c) => c.kind === "add_alarm");
          if (addBtn) {
            ws.send(
              JSON.stringify({
                type: "highlight",
                requestId: `req_ux_${msg.screenRev}`,
                controlId: addBtn.id,
                screenRev: msg.screenRev,
                goalRev: 1,
                guidanceRev: 1,
                cueLabel: "Tap Add",
              })
            );
          }
        }
      });
    });

    await page.goto("/");

    // 1. Voice-assisted onboarding card visible with 3 steps & Listen aloud button
    const wizard = page.getByTestId("onboarding-wizard");
    await expect(wizard).toBeVisible();
    await wizard.getByRole("button", { name: /English/ }).click();
    await page.getByTestId("onboarding-listen-btn").click();
    await page.getByTestId("onboarding-step-2").click();
    await expect(wizard).toContainText("Microphone");
    await page.getByTestId("onboarding-step-3").click();
    await page.getByTestId("onboarding-start-btn").click();
    await expect(wizard).toHaveCount(0);

    // Can re-open onboarding via Guide button
    await page.getByTestId("open-onboarding-btn").click();
    await expect(page.getByTestId("onboarding-wizard")).toBeVisible();
    await page.getByTestId("onboarding-dismiss-btn").click();
    await expect(page.getByTestId("onboarding-wizard")).toHaveCount(0);

    // 2. Floating assistant orb tap expands drawer with Pause, Repeat, Stop
    const orb = page.getByTestId("floating-assistant-orb");
    await expect(orb).toBeVisible();
    await orb.click();
    await expect(page.getByTestId("floating-assistant-drawer")).toBeVisible();
    await expect(page.getByTestId("fab-pause-btn")).toBeVisible();
    await expect(page.getByTestId("fab-repeat-btn")).toBeVisible();
    await expect(page.getByTestId("fab-stop-btn")).toBeVisible();

    // Pause -> sends pause, switches drawer button to Resume
    await page.getByTestId("fab-pause-btn").click();
    await expect
      .poll(() =>
        receivedBySocket[0].some((m) => m.type === "pause" && m.reason === "user_pause")
      )
      .toBe(true);
    await expect(page.getByTestId("fab-resume-btn")).toBeVisible();

    // Resume -> sends resume
    await page.getByTestId("fab-resume-btn").click();
    await expect
      .poll(() =>
        receivedBySocket[0].some((m) => m.type === "resume" && m.reason === "user_resume")
      )
      .toBe(true);

    // Repeat via floating assistant
    await orb.click();
    await page.getByTestId("fab-repeat-btn").click();
    await expect
      .poll(() => receivedBySocket[0].some((m) => m.type === "repeat"))
      .toBe(true);
    // Close drawer
    await orb.click();

    // 3. Auto-reposition & non-overlapping cue check:
    //    (a) orb never overlaps highlight ring
    //    (b) cue badge on "+ Add alarm" NEVER overlaps the Timer tab!
    const overlay = page.getByTestId("highlight-overlay");
    await expect(overlay).toBeVisible();
    const ringBox = await page.locator(".highlight-ring").boundingBox();
    const cueBox = await page.locator(".highlight-cue-badge").boundingBox();
    const timerTabBox = await page.getByRole("tab", { name: "Timer" }).boundingBox();
    const orbBox = await orb.boundingBox();
    expect(ringBox).not.toBeNull();
    expect(cueBox).not.toBeNull();
    expect(timerTabBox).not.toBeNull();
    expect(orbBox).not.toBeNull();

    const cueOverlapsTimer =
      cueBox!.x < timerTabBox!.x + timerTabBox!.width &&
      cueBox!.x + cueBox!.width > timerTabBox!.x &&
      cueBox!.y < timerTabBox!.y + timerTabBox!.height &&
      cueBox!.y + cueBox!.height > timerTabBox!.y;
    expect(cueOverlapsTimer).toBe(false);

    const overlaps =
      orbBox!.x < ringBox!.x + ringBox!.width &&
      orbBox!.x + orbBox!.width > ringBox!.x &&
      orbBox!.y < ringBox!.y + ringBox!.height &&
      orbBox!.y + orbBox!.height > ringBox!.y;
    expect(overlaps).toBe(false);

    // 4. Graceful WS auto-reconnect preserves confirmed goal and sends fresh controls
    await page.getByTestId("text-fallback-input").fill("__DROP_WS__");
    await page.getByTestId("text-send-btn").click();
    await expect(page.getByTestId("reconnecting-banner")).toBeVisible();

    // Wait for automatic reconnect (1s backoff)
    await expect.poll(() => receivedBySocket.length, { timeout: 5000 }).toBeGreaterThanOrEqual(2);
    await expect
      .poll(() =>
        receivedBySocket[1].some(
          (m) =>
            m.type === "start" &&
            m.goal !== null &&
            (m.goal as { hour24: number; minute: number }).hour24 === 6 &&
            (m.goal as { hour24: number; minute: number }).minute === 30
        )
      )
      .toBe(true);
    await expect
      .poll(() => receivedBySocket[1].some((m) => m.type === "controls"))
      .toBe(true);

    // Stop cleanly via floating assistant
    await orb.click();
    await page.getByTestId("fab-stop-btn").click();
    await expect
      .poll(() =>
        receivedBySocket[1].some((m) => m.type === "stop" && m.reason === "user_stop")
      )
      .toBe(true);
  });

  test("Multi-app simulator, Privacy Mode shield, Dark mode, 200% font scale, and zero mobile 390x844 overlap", async ({
    page,
  }) => {
    const receivedV2: ReceivedMsg[] = [];
    await page.routeWebSocket(/\/ws$/, (ws) => {
      ws.onMessage((raw) => {
        if (typeof raw !== "string") return;
        const msg = JSON.parse(raw) as ReceivedMsg;
        receivedV2.push(msg);
        if (msg.type === "start") {
          ws.send(
            JSON.stringify({
              type: "session_ready",
              sessionId: "e2e-v2-ui",
              modelId: "deterministic-local",
              mode: "deterministic",
              locale: msg.locale,
              audioInHz: 16000,
              audioOutHz: 24000,
              fixtureMode: false,
            })
          );
        }
      });
    });

    // Desktop 1280x800 captures & flows
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/");
    await page.locator("#saathi-locale-select").selectOption("en-IN");
    await expect(page.getByTestId("onboarding-wizard")).toBeVisible();
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-onboarding.png",
      fullPage: true,
    });

    // Dismiss onboarding -> Home Hero + Clock + SkyLive visualizer
    await page.getByTestId("onboarding-dismiss-btn").click();
    await expect(page.getByTestId("home-hero")).toBeVisible();
    await expect(page.getByTestId("hero-glass-orb")).toBeVisible();
    await page.waitForTimeout(450);
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-home-light.png",
      fullPage: true,
    });

    // Start session -> SkyLive visualizer active + voice_config sent immediately on open
    await page.getByTestId("start-btn").click();
    await expect(page.getByTestId("skylive-visualizer")).toHaveAttribute(
      "data-skylive-state",
      "listening"
    );
    await expect
      .poll(() =>
        receivedV2.some(
          (m) => m.type === "voice_config" && m.voiceId === "Fola" && m.speechRate === 1
        )
      )
      .toBe(true);
    await page.waitForTimeout(450);
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-skylive.png",
      fullPage: true,
    });

    // Switch to Settings app & toggle Bluetooth
    await page.getByTestId("switch-app-settings").click();
    await expect(page.getByTestId("sim-app-settings")).toBeVisible();
    await page.getByTestId("sim-bluetooth-switch").click();
    await expect(page.getByTestId("sim-bluetooth-switch")).toHaveAttribute(
      "aria-checked",
      "true"
    );
    await page.waitForTimeout(450);
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-settings-app.png",
      fullPage: true,
    });

    // Switch to Banking / UPI -> Privacy Mode shield triggers
    await page.getByTestId("switch-app-banking").click();
    await expect(page.getByTestId("privacy-mode-screen")).toBeVisible();
    await expect(page.getByTestId("highlight-overlay")).toHaveCount(0);
    await page.waitForTimeout(450);
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-privacy-mode.png",
      fullPage: true,
    });
    await page.getByTestId("privacy-resume-btn").click();
    await expect(page.getByTestId("sim-app-settings")).toBeVisible();

    // Language & Voice screen (Fola / Kavi / Meera / Aarav + Slow/Normal/Brisk pace)
    await page.getByTestId("open-language-voice-btn").click();
    await expect(page.getByTestId("language-voice-screen")).toBeVisible();
    await expect(page.getByTestId("voice-preset-fola")).toBeVisible();
    await expect(page.getByTestId("voice-preset-kavi")).toBeVisible();
    await expect(page.getByTestId("voice-preset-meera")).toBeVisible();
    await expect(page.getByTestId("voice-preset-aarav")).toBeVisible();
    await page.getByTestId("pace-step-brisk").click();
    await expect
      .poll(() =>
        receivedV2.some((m) => m.type === "voice_config" && m.speechRate === 1.3)
      )
      .toBe(true);
    await page.getByTestId("pace-step-normal").click();
    await page.waitForTimeout(420);
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-language-voice.png",
      fullPage: true,
    });

    // Settings -> Dark mode + 200% font scale
    await page.getByTestId("open-settings-btn").click();
    await expect(page.getByTestId("settings-screen")).toBeVisible();
    await page.getByTestId("theme-btn-dark").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByTestId("open-settings-btn").click();
    await page.getByTestId("switch-app-clock").click();
    await page.waitForTimeout(450);
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-home-dark.png",
      fullPage: true,
    });

    // 200% font scale screenshot (light)
    await page.getByTestId("open-settings-btn").click();
    await page.getByTestId("theme-btn-light").click();
    await page.getByTestId("font-scale-200").click();
    await expect(page.locator("html")).toHaveAttribute("data-font-scale", "200");
    await page.waitForTimeout(450);
    await page.screenshot({
      path: "../docs/screenshots/after/desktop-font-200.png",
      fullPage: true,
    });
    await page.getByTestId("font-scale-100").click();

    // Mobile 390x844 light & dark + ZERO overlap check between orb and 7:15 AM alarm row!
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId("open-settings-btn").click();
    await page.waitForTimeout(450);

    const mobileOrbBox = await page.getByTestId("floating-assistant-orb").boundingBox();
    const alarmRowBox = await page.locator(".alarm-row").first().boundingBox();
    expect(mobileOrbBox).not.toBeNull();
    expect(alarmRowBox).not.toBeNull();
    const mobileOverlaps =
      mobileOrbBox!.x < alarmRowBox!.x + alarmRowBox!.width &&
      mobileOrbBox!.x + mobileOrbBox!.width > alarmRowBox!.x &&
      mobileOrbBox!.y < alarmRowBox!.y + alarmRowBox!.height &&
      mobileOrbBox!.y + mobileOrbBox!.height > alarmRowBox!.y;
    expect(mobileOverlaps).toBe(false);

    await page.screenshot({
      path: "../docs/screenshots/after/mobile-home-light.png",
      fullPage: true,
    });

    await page.getByTestId("open-settings-btn").click();
    await page.getByTestId("theme-btn-dark").click();
    await page.getByTestId("open-settings-btn").click();
    await page.waitForTimeout(450);
    await page.screenshot({
      path: "../docs/screenshots/after/mobile-home-dark.png",
      fullPage: true,
    });
  });
});
