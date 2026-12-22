rootProject.name = "dispatch"
include("contracts")

dependencyResolutionManagement {
    repositories { mavenCentral() }
    repositoriesMode = RepositoriesMode.FAIL_ON_PROJECT_REPOS
}
