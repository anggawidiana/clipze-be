-- CreateEnum
CREATE TYPE "JobInputType" AS ENUM ('upload', 'url');

-- CreateEnum
CREATE TYPE "JobStatus" AS ENUM ('queued', 'running', 'done', 'error');

-- CreateEnum
CREATE TYPE "JobStage" AS ENUM ('prepare', 'transcribe', 'analyze', 'render', 'done');

-- CreateTable
CREATE TABLE "jobs" (
    "id" VARCHAR(12) NOT NULL,
    "inputType" "JobInputType" NOT NULL,
    "sourceUrl" TEXT,
    "sourceFileName" TEXT,
    "title" TEXT,
    "thumbnailPath" TEXT,
    "status" "JobStatus" NOT NULL DEFAULT 'queued',
    "stage" "JobStage",
    "progress" INTEGER NOT NULL DEFAULT 0,
    "engine" TEXT,
    "durationSeconds" INTEGER,
    "language" TEXT,
    "aspectRatio" TEXT,
    "errorMessage" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,
    "startedAt" TIMESTAMP(3),
    "finishedAt" TIMESTAMP(3),

    CONSTRAINT "jobs_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "clips" (
    "id" UUID NOT NULL,
    "jobId" VARCHAR(12) NOT NULL,
    "order" INTEGER NOT NULL,
    "title" TEXT,
    "reason" TEXT,
    "score" INTEGER NOT NULL,
    "startSeconds" DOUBLE PRECISION NOT NULL,
    "endSeconds" DOUBLE PRECISION NOT NULL,
    "fileName" TEXT NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "clips_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "jobs_createdAt_idx" ON "jobs"("createdAt");

-- CreateIndex
CREATE INDEX "clips_jobId_idx" ON "clips"("jobId");

-- CreateIndex
CREATE UNIQUE INDEX "clips_jobId_order_key" ON "clips"("jobId", "order");

-- AddForeignKey
ALTER TABLE "clips" ADD CONSTRAINT "clips_jobId_fkey" FOREIGN KEY ("jobId") REFERENCES "jobs"("id") ON DELETE CASCADE ON UPDATE CASCADE;
