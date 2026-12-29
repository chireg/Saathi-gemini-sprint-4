plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.serialization")
}

val defaultWsUrlFallback = "ws://10.0.2.2:8080/ws"
val configuredWsUrl = (project.findProperty("saathiWsUrl") as? String)
    ?.trim()
    ?.takeIf { it.isNotEmpty() }
val hasCustomWsUrl = configuredWsUrl != null
val resolvedDefaultWsUrl = (configuredWsUrl ?: defaultWsUrlFallback)
    .replace("\\", "\\\\")
    .replace("\"", "\\\"")

fun readExternalSigningValue(name: String): String? =
    (project.findProperty(name) as? String)?.trim()?.takeIf { it.isNotEmpty() }
        ?: System.getenv(name)?.trim()?.takeIf { it.isNotEmpty() }

val releaseKeystorePath = readExternalSigningValue("SAATHI_KEYSTORE_PATH")
val releaseKeystoreFile = releaseKeystorePath?.let { file(it) }?.takeIf { it.exists() }
val releaseKeystorePassword = readExternalSigningValue("SAATHI_KEYSTORE_PASSWORD")
val releaseKeyAlias = readExternalSigningValue("SAATHI_KEY_ALIAS")
val releaseKeyPassword = readExternalSigningValue("SAATHI_KEY_PASSWORD")
val hasReleaseSigning = releaseKeystoreFile != null &&
    releaseKeystorePassword != null &&
    releaseKeyAlias != null &&
    releaseKeyPassword != null

android {
    namespace = "com.saathi.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.saathi.app"
        minSdk = 26
        targetSdk = 36
        versionCode = 3
        versionName = "0.1.3"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "DEFAULT_WS_URL", "\"$resolvedDefaultWsUrl\"")
        buildConfigField("boolean", "HAS_CUSTOM_WS_URL", hasCustomWsUrl.toString())
    }

    if (hasReleaseSigning) {
        signingConfigs {
            create("release") {
                storeFile = releaseKeystoreFile
                storePassword = releaseKeystorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
        debug {
            isDebuggable = true
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        buildConfig = true
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("com.google.android.material:material:1.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
}
