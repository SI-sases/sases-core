package com.sases.localprototype;

import android.graphics.Bitmap;
import android.media.MediaMetadataRetriever;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;

public final class MediaInfo {
    private MediaInfo() {
    }

    public static String probe(String path) throws Exception {
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            retriever.setDataSource(path);
            JSONObject result = new JSONObject();
            result.put("path", path);
            result.put("size", new File(path).length());
            String duration = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
            result.put("duration", duration == null ? 0.0 : Double.parseDouble(duration) / 1000.0);
            boolean hasVideo = "yes".equals(retriever.extractMetadata(
                    MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO));
            boolean hasAudio = "yes".equals(retriever.extractMetadata(
                    MediaMetadataRetriever.METADATA_KEY_HAS_AUDIO));
            result.put("has_video", hasVideo);
            result.put("has_audio", hasAudio);
            JSONArray streams = new JSONArray();
            if (hasVideo) {
                String mime = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_MIMETYPE);
                String width = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH);
                String height = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT);
                streams.put("Video: " + (mime == null ? "" : mime) + " "
                        + (width == null ? "?" : width) + "x" + (height == null ? "?" : height));
            }
            if (hasAudio) {
                String mime = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_MIMETYPE);
                streams.put("Audio: " + (mime == null ? "" : mime));
            }
            result.put("streams", streams);
            return result.toString();
        } finally {
            retriever.release();
        }
    }

    public static String thumbnail(String path, double timeSeconds, int width, String output) throws Exception {
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            retriever.setDataSource(path);
            long micros = Math.max(0L, (long) (timeSeconds * 1_000_000.0));
            Bitmap bitmap = retriever.getFrameAtTime(micros, MediaMetadataRetriever.OPTION_CLOSEST_SYNC);
            if (bitmap == null) {
                throw new IllegalStateException("no frame at requested time");
            }
            if (width > 0 && bitmap.getWidth() > width) {
                int height = Math.max(1, Math.round(bitmap.getHeight() * (width / (float) bitmap.getWidth())));
                Bitmap scaled = Bitmap.createScaledBitmap(bitmap, width, height, true);
                bitmap.recycle();
                bitmap = scaled;
            }
            try (FileOutputStream out = new FileOutputStream(output)) {
                bitmap.compress(Bitmap.CompressFormat.JPEG, 86, out);
            }
            bitmap.recycle();
            return output;
        } finally {
            retriever.release();
        }
    }
}
