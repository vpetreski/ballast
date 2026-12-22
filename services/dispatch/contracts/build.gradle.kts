// The generated protobuf classes of contracts/gen, compiled as they are: our own code is held to stricter rules.
plugins { kotlin("jvm") }

sourceSets.main {
    java.srcDir("../../../contracts/gen/java")
    kotlin.srcDir("../../../contracts/gen/kotlin")
}

dependencies { api("com.google.protobuf:protobuf-kotlin:4.37.1") }

kotlin.compilerOptions.jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_25
tasks.withType<JavaCompile> { options.release = 25 }
