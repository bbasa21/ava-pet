package org.ava.avapet;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import java.io.File;
import java.io.FileInputStream;
import java.io.OutputStream;
import java.security.MessageDigest;

public final class AvaPackageInstaller {
    private static final String PACKAGE_NAME = "org.ava.avapet";

    private AvaPackageInstaller() {}

    public static boolean installApk(Activity activity, String apkPath) throws Exception {
        File apk = new File(apkPath);
        if (!apk.isFile() || apk.length() <= 0) {
            throw new IllegalArgumentException("Downloaded APK is missing or empty.");
        }

        PackageManager packageManager = activity.getPackageManager();
        PackageInfo candidate = packageManager.getPackageArchiveInfo(
            apk.getAbsolutePath(), PackageManager.GET_SIGNING_CERTIFICATES
        );
        if (candidate == null || candidate.applicationInfo == null) {
            throw new IllegalArgumentException("Downloaded file is not a readable Android APK.");
        }
        if (!PACKAGE_NAME.equals(candidate.packageName)) {
            throw new IllegalArgumentException(
                "Wrong APK package: expected " + PACKAGE_NAME + " but received " +
                candidate.packageName
            );
        }

        PackageInfo installed;
        try {
            installed = packageManager.getPackageInfo(
                PACKAGE_NAME, PackageManager.GET_SIGNING_CERTIFICATES
            );
        } catch (PackageManager.NameNotFoundException missing) {
            throw new IllegalStateException(
                "AVA PET is not currently installed; refusing an unexpected first install."
            );
        }

        long candidateVersion = candidate.getLongVersionCode();
        long installedVersion = installed.getLongVersionCode();
        if (candidateVersion <= installedVersion) {
            throw new IllegalArgumentException(
                "APK version is not newer (installed=" + installedVersion +
                ", downloaded=" + candidateVersion + ")."
            );
        }

        // Validate signing compatibility before creating an install session.
        // The candidate certificate must belong to the installed app's signing
        // history; otherwise Android would reject the update and retain the app.
        if (candidate.signingInfo == null || installed.signingInfo == null) {
            throw new SecurityException("Could not read APK signing information.");
        }
        Signature[] candidateSigners = candidate.signingInfo.getApkContentsSigners();
        if (candidateSigners == null || candidateSigners.length == 0) {
            throw new SecurityException("Downloaded APK has no signing certificate.");
        }
        for (Signature signer : candidateSigners) {
            byte[] certificateDigest = MessageDigest.getInstance("SHA-256")
                .digest(signer.toByteArray());
            if (!packageManager.hasSigningCertificate(
                    PACKAGE_NAME, certificateDigest, PackageManager.CERT_INPUT_SHA256)) {
                throw new SecurityException(
                    "APK signing key does not match the installed AVA PET. " +
                    "The existing app was kept unchanged."
                );
            }
        }

        if (Build.VERSION.SDK_INT >= 26 &&
                !packageManager.canRequestPackageInstalls()) {
            Intent settings = new Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:" + activity.getPackageName())
            );
            settings.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            activity.startActivity(settings);
            return false;
        }

        PackageInstaller installer = packageManager.getPackageInstaller();
        PackageInstaller.SessionParams params =
            new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(PACKAGE_NAME);

        int sessionId = installer.createSession(params);
        PackageInstaller.Session session = null;
        boolean committed = false;
        try {
            session = installer.openSession(sessionId);
            try (FileInputStream input = new FileInputStream(apk);
                 OutputStream output = session.openWrite(
                     "ava-pet-update.apk", 0, apk.length()
                 )) {
                byte[] buffer = new byte[64 * 1024];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                session.fsync(output);
            }

            Intent statusIntent = new Intent(activity, AvaInstallStatusReceiver.class);
            statusIntent.setAction("org.ava.avapet.INSTALL_STATUS");

            // PackageInstaller attaches result extras to this mutable PendingIntent.
            // The receiver is explicit, so it cannot be redirected to another component.
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 31) {
                flags |= PendingIntent.FLAG_MUTABLE;
            }

            PendingIntent status = PendingIntent.getBroadcast(
                activity, sessionId, statusIntent, flags
            );
            session.commit(status.getIntentSender());
            committed = true;
        } catch (Exception error) {
            if (!committed) {
                try {
                    installer.abandonSession(sessionId);
                } catch (Exception ignored) {
                    // Preserve the original installation error.
                }
            }
            throw error;
        } finally {
            if (session != null) {
                session.close();
            }
        }
        return true;
    }
}
