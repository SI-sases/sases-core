package com.sases.localprototype;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Rect;
import android.media.MediaMetadataRetriever;
import android.net.Uri;
import android.os.Handler;
import android.os.HandlerThread;

import androidx.media3.common.Effect;
import androidx.media3.common.MediaItem;
import androidx.media3.common.MimeTypes;
import androidx.media3.effect.ScaleAndRotateTransformation;
import androidx.media3.transformer.Composition;
import androidx.media3.transformer.EditedMediaItem;
import androidx.media3.transformer.EditedMediaItemSequence;
import androidx.media3.transformer.Effects;
import androidx.media3.transformer.ExportException;
import androidx.media3.transformer.ExportResult;
import androidx.media3.transformer.Transformer;

import java.io.File;
import java.io.FileOutputStream;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Native Android media editing adapter backed by Media3 Transformer. */
public final class LocalMediaTransformer {
    private LocalMediaTransformer() {
    }

    private static String run(Context context, Composition composition, String output) throws Exception {
        File out = new File(output);
        if (out.exists() && !out.delete()) {
            throw new IllegalStateException("cannot replace output file");
        }
        final CountDownLatch done = new CountDownLatch(1);
        final AtomicReference<Throwable> error = new AtomicReference<>();
        Transformer.Listener listener = new Transformer.Listener() {
            @Override
            public void onCompleted(Composition composition, ExportResult result) {
                done.countDown();
            }

            @Override
            public void onError(Composition composition, ExportResult result, ExportException exception) {
                error.set(exception);
                done.countDown();
            }
        };
        final HandlerThread thread = new HandlerThread("sases-media3");
        thread.start();
        final Handler handler = new Handler(thread.getLooper());
        final AtomicReference<Transformer> current = new AtomicReference<>();
        handler.post(() -> {
            try {
                Transformer transformer = new Transformer.Builder(context)
                        .setVideoMimeType(MimeTypes.VIDEO_H264)
                        .setAudioMimeType(MimeTypes.AUDIO_AAC)
                        .addListener(listener)
                        .build();
                current.set(transformer);
                transformer.start(composition, output);
            } catch (Throwable throwable) {
                error.set(throwable);
                done.countDown();
            }
        });
        try {
            if (!done.await(240, TimeUnit.SECONDS)) {
                Transformer transformer = current.get();
                if (transformer != null) handler.post(transformer::cancel);
                throw new IllegalStateException("media transformation timed out");
            }
            if (error.get() != null) {
                throw new IllegalStateException("media transformation failed: " + error.get().getMessage());
            }
            return output;
        } finally {
            thread.quitSafely();
        }
    }

    private static MediaItem item(String path, double startSeconds, double endSeconds) {
        MediaItem.Builder builder = new MediaItem.Builder().setUri(Uri.fromFile(new File(path)));
        if (startSeconds >= 0 || endSeconds > 0) {
            MediaItem.ClippingConfiguration.Builder clip = new MediaItem.ClippingConfiguration.Builder();
            if (startSeconds >= 0) clip.setStartPositionMs((long) (startSeconds * 1000.0));
            if (endSeconds > 0) clip.setEndPositionMs((long) (endSeconds * 1000.0));
            builder.setClippingConfiguration(clip.build());
        }
        return builder.build();
    }

    private static Composition composition(EditedMediaItem item, boolean audioOnly,
                                           boolean withAudio) {
        EditedMediaItemSequence sequence;
        if (audioOnly) {
            sequence = EditedMediaItemSequence.withAudioFrom(List.of(item));
        } else if (!withAudio) {
            sequence = EditedMediaItemSequence.withVideoFrom(List.of(item));
        } else {
            sequence = EditedMediaItemSequence.withAudioAndVideoFrom(List.of(item));
        }
        return new Composition.Builder(sequence).build();
    }

    public static String trim(Context context, String path, double startSeconds,
                              double endSeconds, boolean audioOnly, String output) throws Exception {
        EditedMediaItem.Builder item = new EditedMediaItem.Builder(item(path, startSeconds, endSeconds));
        if (audioOnly) item.setRemoveVideo(true);
        return run(context, composition(item.build(), audioOnly, true), output);
    }

    public static String extractAudio(Context context, String path, String output) throws Exception {
        return trim(context, path, -1, -1, true, output);
    }

    public static String removeAudio(Context context, String path, String output) throws Exception {
        EditedMediaItem item = new EditedMediaItem.Builder(item(path, -1, -1))
                .setRemoveAudio(true).build();
        return run(context, composition(item, false, false), output);
    }

    public static String transcode(Context context, String path, String output,
                                   int width, int height, int fps) throws Exception {
        MediaItem mediaItem = item(path, -1, -1);
        EditedMediaItem.Builder builder = new EditedMediaItem.Builder(mediaItem);
        if (fps > 0) builder.setFrameRate(fps);
        if (width > 0 && height > 0) {
            MediaMetadataRetriever retriever = new MediaMetadataRetriever();
            try {
                retriever.setDataSource(path);
                int inWidth = Integer.parseInt(retriever.extractMetadata(
                        MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH));
                int inHeight = Integer.parseInt(retriever.extractMetadata(
                        MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT));
                if (inWidth > 0 && inHeight > 0) {
                    List<Effect> videoEffects = new ArrayList<>();
                    videoEffects.add(new ScaleAndRotateTransformation.Builder()
                            .setScale((float) width / inWidth, (float) height / inHeight).build());
                    builder.setEffects(new Effects(Collections.emptyList(), videoEffects));
                }
            } finally {
                retriever.release();
            }
        }
        return run(context, composition(builder.build(), false, true), output);
    }

    public static String concat(Context context, List<String> inputs, boolean withAudio,
                                boolean audioOnly, String output) throws Exception {
        List<EditedMediaItem> items = new ArrayList<>();
        for (String path : inputs) {
            EditedMediaItem.Builder builder = new EditedMediaItem.Builder(item(path, -1, -1));
            if (audioOnly) builder.setRemoveVideo(true);
            if (!withAudio && !audioOnly) builder.setRemoveAudio(true);
            items.add(builder.build());
        }
        Composition composition;
        if (audioOnly) {
            composition = new Composition.Builder(EditedMediaItemSequence.withAudioFrom(items)).build();
        } else if (!withAudio) {
            composition = new Composition.Builder(EditedMediaItemSequence.withVideoFrom(items)).build();
        } else {
            composition = new Composition.Builder(EditedMediaItemSequence.withAudioAndVideoFrom(items)).build();
        }
        return run(context, composition, output);
    }

    public static String muxAudio(Context context, String videoPath, String audioPath,
                                  String output) throws Exception {
        EditedMediaItem video = new EditedMediaItem.Builder(item(videoPath, -1, -1))
                .setRemoveAudio(true).build();
        EditedMediaItem audio = new EditedMediaItem.Builder(item(audioPath, -1, -1))
                .setRemoveVideo(true).build();
        EditedMediaItemSequence videoSequence = EditedMediaItemSequence.withVideoFrom(List.of(video));
        EditedMediaItemSequence audioSequence = EditedMediaItemSequence.withAudioFrom(List.of(audio));
        Composition composition = new Composition.Builder(
                List.of(videoSequence, audioSequence)).build();
        return run(context, composition, output);
    }

    private static File prepareImage(Context context, String path, int width, int height,
                                     String fit, int background, int index) throws Exception {
        Bitmap source = BitmapFactory.decodeFile(path);
        if (source == null || source.getWidth() <= 0 || source.getHeight() <= 0) {
            throw new IllegalArgumentException("invalid image: " + path);
        }
        Bitmap target = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(target);
        canvas.drawColor(background);
        float sx = width / (float) source.getWidth();
        float sy = height / (float) source.getHeight();
        float scaleX = sx, scaleY = sy;
        String mode = fit == null ? "contain" : fit.trim().toLowerCase();
        if ("contain".equals(mode)) {
            float s = Math.min(sx, sy);
            scaleX = scaleY = s;
        } else if ("cover".equals(mode)) {
            float s = Math.max(sx, sy);
            scaleX = scaleY = s;
        }
        float dw = source.getWidth() * scaleX;
        float dh = source.getHeight() * scaleY;
        float left = (width - dw) / 2f;
        float top = (height - dh) / 2f;
        Rect dst = new Rect(Math.round(left), Math.round(top),
                Math.round(left + dw), Math.round(top + dh));
        canvas.drawBitmap(source, null, dst, new Paint(Paint.FILTER_BITMAP_FLAG));
        File out = File.createTempFile("sases-compose-" + index + "-", ".jpg", context.getCacheDir());
        try (FileOutputStream stream = new FileOutputStream(out)) {
            if (!target.compress(Bitmap.CompressFormat.JPEG, 90, stream)) {
                throw new IllegalStateException("failed to encode composed frame");
            }
        } finally {
            source.recycle();
            target.recycle();
        }
        return out;
    }

    public static String composeImagesAudio(Context context, List<String> imagePaths,
                                            String audioPath, String output,
                                            int width, int height, int fps,
                                            String fit, String background,
                                            double durationSeconds,
                                            double imageDurationSeconds,
                                            boolean audioLoop) throws Exception {
        if (imagePaths == null || imagePaths.isEmpty()) {
            throw new IllegalArgumentException("compose requires at least one image");
        }
        int w = width > 0 ? width : 512;
        int h = height > 0 ? height : 512;
        int rate = fps > 0 ? fps : 25;
        int bg = Color.BLACK;
        if (background != null && !background.trim().isEmpty()) {
            try {
                bg = Color.parseColor(background.trim());
            } catch (Exception ignored) {
                bg = Color.BLACK;
            }
        }
        double audioSeconds = 0;
        if (audioPath != null && !audioPath.trim().isEmpty()) {
            MediaMetadataRetriever retriever = new MediaMetadataRetriever();
            try {
                retriever.setDataSource(audioPath);
                String raw = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
                audioSeconds = raw == null ? 0 : Long.parseLong(raw) / 1000.0;
            } finally {
                retriever.release();
            }
        }
        int count = imagePaths.size();
        double perImage;
        if (durationSeconds > 0) {
            perImage = durationSeconds / count;
        } else if (imageDurationSeconds > 0) {
            perImage = imageDurationSeconds;
        } else if (audioSeconds > 0) {
            perImage = audioSeconds / count;
        } else {
            perImage = 3.0;
        }
        perImage = Math.max(0.1, perImage);
        long perMs = Math.max(100L, Math.round(perImage * 1000.0));
        double totalSeconds = perImage * count;
        List<File> temps = new ArrayList<>();
        try {
            List<EditedMediaItem> imageItems = new ArrayList<>();
            int idx = 0;
            for (String path : imagePaths) {
                File frame = prepareImage(context, path, w, h, fit, bg, idx++);
                temps.add(frame);
                MediaItem imageItem = new MediaItem.Builder()
                        .setUri(Uri.fromFile(frame))
                        .setMimeType("image/jpeg")
                        .setImageDurationMs(perMs)
                        .build();
                EditedMediaItem.Builder builder = new EditedMediaItem.Builder(imageItem)
                        .setDurationUs(perMs * 1000L);
                builder.setFrameRate(rate);
                imageItems.add(builder.build());
            }
            List<EditedMediaItemSequence> sequences = new ArrayList<>();
            sequences.add(EditedMediaItemSequence.withVideoFrom(imageItems));
            if (audioPath != null && !audioPath.trim().isEmpty()) {
                List<EditedMediaItem> audioItems = new ArrayList<>();
                int repeats = 1;
                if (audioLoop && audioSeconds > 0) {
                    repeats = (int) Math.max(1, Math.ceil(totalSeconds / audioSeconds));
                }
                for (int i = 0; i < repeats; i++) {
                    audioItems.add(new EditedMediaItem.Builder(item(audioPath, -1, -1))
                            .setRemoveVideo(true).build());
                }
                sequences.add(EditedMediaItemSequence.withAudioFrom(audioItems));
            }
            Composition composition = new Composition.Builder(sequences).build();
            return run(context, composition, output);
        } finally {
            for (File file : temps) {
                //noinspection ResultOfMethodCallIgnored
                file.delete();
            }
        }
    }

    public static String audioToVideo(Context context, String audioPath, String output,
                                      int width, int height, int fps) throws Exception {
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        long durationMs;
        try {
            retriever.setDataSource(audioPath);
            String raw = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
            durationMs = raw == null ? 0 : Long.parseLong(raw);
        } finally {
            retriever.release();
        }
        if (durationMs <= 0) {
            throw new IllegalArgumentException("audio duration unavailable");
        }
        int w = width > 0 ? width : 512;
        int h = height > 0 ? height : 512;
        File image = File.createTempFile("sases-color-", ".jpg", context.getCacheDir());
        try {
            Bitmap bitmap = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
            Canvas canvas = new Canvas(bitmap);
            canvas.drawColor(Color.BLACK);
            try (FileOutputStream stream = new FileOutputStream(image)) {
                if (!bitmap.compress(Bitmap.CompressFormat.JPEG, 90, stream)) {
                    throw new IllegalStateException("failed to create color frame");
                }
            } finally {
                bitmap.recycle();
            }
            MediaItem imageItem = new MediaItem.Builder()
                    .setUri(Uri.fromFile(image))
                    .setMimeType("image/jpeg")
                    .setImageDurationMs(durationMs)
                    .build();
            EditedMediaItem.Builder imageBuilder = new EditedMediaItem.Builder(imageItem)
                    .setDurationUs(durationMs * 1000L);
            if (fps > 0) imageBuilder.setFrameRate(fps);
            EditedMediaItem imageEdited = imageBuilder.build();
            EditedMediaItem audioEdited = new EditedMediaItem.Builder(item(audioPath, -1, -1))
                    .setRemoveVideo(true).build();
            Composition composition = new Composition.Builder(List.of(
                    EditedMediaItemSequence.withVideoFrom(List.of(imageEdited)),
                    EditedMediaItemSequence.withAudioFrom(List.of(audioEdited))
            )).build();
            return run(context, composition, output);
        } finally {
            image.delete();
        }
    }
}
