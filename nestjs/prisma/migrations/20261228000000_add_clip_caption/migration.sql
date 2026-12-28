-- AlterTable
ALTER TABLE "clips" ADD COLUMN "caption" TEXT,
ADD COLUMN "hashtags" TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[];
