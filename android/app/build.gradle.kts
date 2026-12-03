// =============================================================================
// The family app "Elder Activity" (ADR 0037)
// =============================================================================
// No Kotlin or Java of its own: Google's Android Browser Helper library opens
// the website in a Trusted Web Activity. Everything is set in AndroidManifest.xml
// and res/values/strings.xml.
//
// Release builds are signed with the family app's upload key when the SIGNING_*
// variables are set (.github/workflows/family-app.yml); Google Play re-signs them
// with the app signing key it keeps. Without them (pull requests, local builds),
// release builds are left unsigned and debug builds are unaffected.
// =============================================================================

plugins {
    id("com.android.application")
}

android {
    namespace = "au.com.techdatainnovate.elderactivity"

    compileSdk {
        version = release(37) { minorApiLevel = 1 }
    }

    defaultConfig {
        applicationId = "au.com.techdatainnovate.elderactivity"
        // Android 8 and newer: families' phones are often older than the person's.
        minSdk = 26
        targetSdk = 37
        // Bump versionCode by 1 for every upload to Google Play (it refuses one it has seen).
        versionCode = 1
        versionName = "1.0.0"
    }

    val uploadKey = System.getenv("SIGNING_STORE_FILE")?.takeIf { it.isNotBlank() }
    signingConfigs {
        if (uploadKey != null) {
            create("upload") {
                storeFile = file(uploadKey)
                storePassword = System.getenv("SIGNING_STORE_PASSWORD")
                keyAlias = System.getenv("SIGNING_KEY_ALIAS")
                keyPassword = System.getenv("SIGNING_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            // Almost no code of its own to shrink; a crash report then reads the same as the library.
            isMinifyEnabled = false
            if (uploadKey != null) signingConfig = signingConfigs.getByName("upload")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    lint {
        abortOnError = true
        checkReleaseBuilds = true
    }
}

dependencies {
    // Trusted Web Activity launcher, from Google's Maven repository.
    implementation("com.google.androidbrowserhelper:androidbrowserhelper:2.5.0")
}
