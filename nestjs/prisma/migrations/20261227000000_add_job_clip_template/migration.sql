-- CreateEnum
CREATE TYPE "ClipTemplate" AS ENUM ('none', 'title_card');

-- AlterTable
ALTER TABLE "jobs" ADD COLUMN "clipTemplate" "ClipTemplate" NOT NULL DEFAULT 'none';
