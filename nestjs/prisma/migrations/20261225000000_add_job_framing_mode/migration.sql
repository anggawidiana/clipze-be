-- CreateEnum
CREATE TYPE "FramingMode" AS ENUM ('pad', 'smart');

-- AlterTable
ALTER TABLE "jobs" ADD COLUMN "framingMode" "FramingMode" NOT NULL DEFAULT 'pad';
