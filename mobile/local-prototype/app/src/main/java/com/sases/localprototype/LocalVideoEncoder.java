package com.sases.localprototype;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.MediaMuxer;
import android.util.Log;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Arrays;

public class LocalVideoEncoder {
    private static final String TAG = "SASES_VIDEO";
    private static final int TIMEOUT_US = 10000;

    private static final class MuxState {
        int track = -1;
        boolean started = false;
    }

    public static String encodeFrames(String framesDir, String outputPath, int fps) throws Exception {
        File dir = new File(framesDir);
        File[] files = dir.listFiles((d, name) -> name.endsWith(".png"));
        if (files == null || files.length == 0) {
            throw new IllegalArgumentException("no video frames found");
        }
        Arrays.sort(files, (a, b) -> a.getName().compareTo(b.getName()));
        Bitmap first = BitmapFactory.decodeFile(files[0].getAbsolutePath());
        if (first == null) {
            throw new IllegalArgumentException("cannot decode first frame");
        }
        int width = first.getWidth();
        int height = first.getHeight();
        if (width < 64 || height < 64 || (width & 1) != 0 || (height & 1) != 0) {
            first.recycle();
            throw new IllegalArgumentException("video dimensions must be even and >= 64: " + width + "x" + height);
        }

        MediaFormat format = MediaFormat.createVideoFormat("video/avc", width, height);
        format.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420Flexible);
        format.setInteger(MediaFormat.KEY_BIT_RATE, Math.max(500000, width * height * 4));
        format.setInteger(MediaFormat.KEY_FRAME_RATE, Math.max(1, fps));
        format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);

        MediaCodec codec = MediaCodec.createEncoderByType("video/avc");
        MuxState state = new MuxState();
        MediaMuxer muxer = new MediaMuxer(outputPath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
        try {
            codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            codec.start();
            for (int i = 0; i < files.length; i++) {
                Bitmap bmp;
                if (i == 0) {
                    bmp = first;
                } else {
                    bmp = BitmapFactory.decodeFile(files[i].getAbsolutePath());
                    if (bmp == null) {
                        throw new IllegalStateException("cannot decode frame " + files[i].getName());
                    }
                }
                byte[] yuv = bitmapToI420(bmp, width, height);
                if (i > 0) {
                    bmp.recycle();
                }
                drain(codec, muxer, state, 0);

                int inIndex = codec.dequeueInputBuffer(TIMEOUT_US);
                while (inIndex < 0) {
                    drain(codec, muxer, state, TIMEOUT_US);
                    inIndex = codec.dequeueInputBuffer(TIMEOUT_US);
                }
                ByteBuffer input = codec.getInputBuffer(inIndex);
                if (input == null || input.capacity() < yuv.length) {
                    throw new IllegalStateException("encoder input buffer too small");
                }
                input.clear();
                input.put(yuv);
                long presentationUs = (long) i * 1000000L / Math.max(1, fps);
                codec.queueInputBuffer(inIndex, 0, yuv.length, presentationUs, 0);
                drain(codec, muxer, state, 0);
            }
            int inIndex = codec.dequeueInputBuffer(TIMEOUT_US);
            while (inIndex < 0) {
                drain(codec, muxer, state, TIMEOUT_US);
                inIndex = codec.dequeueInputBuffer(TIMEOUT_US);
            }
            codec.queueInputBuffer(inIndex, 0, 0,
                    (long) files.length * 1000000L / Math.max(1, fps),
                    MediaCodec.BUFFER_FLAG_END_OF_STREAM);
            boolean eos = false;
            while (!eos) {
                eos = drain(codec, muxer, state, TIMEOUT_US);
            }
            Log.i(TAG, "ENCODE_OK " + outputPath + " " + width + "x" + height + " frames=" + files.length);
            return outputPath;
        } finally {
            try {
                codec.stop();
            } catch (Exception ignored) {
            }
            try {
                codec.release();
            } catch (Exception ignored) {
            }
            try {
                if (state.started) {
                    muxer.stop();
                }
            } catch (Exception ignored) {
            }
            try {
                muxer.release();
            } catch (Exception ignored) {
            }
            try {
                first.recycle();
            } catch (Exception ignored) {
            }
        }
    }

    private static boolean drain(MediaCodec codec, MediaMuxer muxer, MuxState state, long timeoutUs)
            throws IOException {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (true) {
            int outIndex = codec.dequeueOutputBuffer(info, timeoutUs);
            if (outIndex == MediaCodec.INFO_TRY_AGAIN_LATER) {
                return false;
            }
            if (outIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                if (state.started) {
                    throw new IllegalStateException("output format changed after muxer start");
                }
                state.track = muxer.addTrack(codec.getOutputFormat());
                muxer.start();
                state.started = true;
                continue;
            }
            if (outIndex < 0) {
                continue;
            }
            if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                info.size = 0;
            }
            if (info.size > 0 && state.started) {
                ByteBuffer out = codec.getOutputBuffer(outIndex);
                if (out == null) {
                    throw new IllegalStateException("encoder output buffer is null");
                }
                out.position(info.offset);
                out.limit(info.offset + info.size);
                muxer.writeSampleData(state.track, out, info);
            }
            boolean eos = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
            codec.releaseOutputBuffer(outIndex, false);
            if (eos) {
                return true;
            }
        }
    }

    private static byte[] bitmapToI420(Bitmap bitmap, int width, int height) {
        int[] argb = new int[width * height];
        bitmap.getPixels(argb, 0, width, 0, 0, width, height);
        byte[] out = new byte[width * height * 3 / 2];
        int ySize = width * height;
        int uSize = ySize / 4;
        int yp = 0;
        int up = ySize;
        int vp = ySize + uSize;
        int uvWidth = width / 2;
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                int color = argb[y * width + x];
                int r = (color >> 16) & 255;
                int g = (color >> 8) & 255;
                int b = color & 255;
                int yy = ((66 * r + 129 * g + 25 * b + 128) >> 8) + 16;
                out[yp++] = (byte) clamp(yy);
                if ((x & 1) == 0 && (y & 1) == 0) {
                    int u = ((-38 * r - 74 * g + 112 * b + 128) >> 8) + 128;
                    int v = ((112 * r - 94 * g - 18 * b + 128) >> 8) + 128;
                    int uvIndex = (y / 2) * uvWidth + (x / 2);
                    out[up + uvIndex] = (byte) clamp(u);
                    out[vp + uvIndex] = (byte) clamp(v);
                }
            }
        }
        return out;
    }

    private static int clamp(int value) {
        return value < 0 ? 0 : (value > 255 ? 255 : value);
    }
}
