-- CreateEnum
CREATE TYPE "SubtitlePreset" AS ENUM ('none', 'bold', 'clean', 'classic');

-- AlterTable
ALTER TABLE "jobs" ADD COLUMN "subtitlePreset" "SubtitlePreset" NOT NULL DEFAULT 'none';
