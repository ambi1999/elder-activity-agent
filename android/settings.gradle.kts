// =============================================================================
// The family app: settings (ADR 0037)
// =============================================================================
// "Elder Activity" on Google Play is this website in a Trusted Web Activity:
// Chrome shows the site full screen, with no address bar, once the site's
// /.well-known/assetlinks.json names this app. There is no app code to keep in
// step with the website: every change to the website is in the app at once.
//
// Open THIS folder (android/) in Android Studio, not the repository root.
// =============================================================================

pluginManagement {
    repositories {
        google {
            // Only Google's own artifacts come from Google's repository, so a
            // look-alike package can't be picked up from the wrong place.
            content {
                includeGroupByRegex("com\\.android.*")
                includeGroupByRegex("com\\.google.*")
                includeGroupByRegex("androidx.*")
            }
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    // Modules may not declare their own repositories: one list, reviewed in one place.
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google {
            content {
                includeGroupByRegex("com\\.android.*")
                includeGroupByRegex("com\\.google.*")
                includeGroupByRegex("androidx.*")
            }
        }
        mavenCentral()
    }
}

rootProject.name = "elder-activity-family-app"

include(":app")
