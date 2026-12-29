# Keep Saathi protocol serialization models intact for R8/ProGuard.
-keepattributes *Annotation*, Signature, InnerClasses, EnclosingMethod
-keepclassmembers class kotlinx.serialization.json.** { *; }
-keep @kotlinx.serialization.Serializable class com.saathi.app.protocol.** { *; }
-keepclassmembers class com.saathi.app.protocol.** {
    *** Companion;
}
-keepclasseswithmembers class com.saathi.app.protocol.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class com.saathi.app.protocol.**$$serializer { *; }

# Keep kotlinx.serialization runtime serializers and annotations.
-keepattributes RuntimeVisibleAnnotations, AnnotationDefault
-keepclassmembers class kotlinx.serialization.** {
    *** INSTANCE;
}
-if @kotlinx.serialization.Serializable class **
-keepclassmembers class <1> {
    static <1>$Companion Companion;
}
-if @kotlinx.serialization.Serializable class ** {
    static **$* *;
}
-keepclassmembers class <2>$<3> {
    kotlinx.serialization.KSerializer serializer(...);
}
-if @kotlinx.serialization.Serializable class **
-keepclassmembers class <1> {
    kotlinx.serialization.KSerializer serializer(...);
}

# OkHttp and Okio keep & optional TLS provider warnings.
-keep class okhttp3.** { *; }
-keep interface okhttp3.** { *; }
-dontwarn okhttp3.**
-keep class okio.** { *; }
-dontwarn okio.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**

# Keep Android AccessibilityService and foreground Service components.
-keep public class * extends android.accessibilityservice.AccessibilityService { *; }
-keep public class * extends android.app.Service { *; }
-keep class com.saathi.app.accessibility.SaathiAccessibilityService { *; }
-keep class com.saathi.app.audio.SaathiMicrophoneService { *; }
